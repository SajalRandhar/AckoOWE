"""Frontend / product-analytics event discovery.

Sources, in order of trust for "did the customer reach this screen":
  1. Segment warehouse datasets in BigQuery (sg_<source>_prod): one table per event, partitioned
     by _PARTITIONTIME, so volumes cost 0 bytes. Works with no extra keys.
  2. Amplitude taxonomy API (AMPLITUDE_API_KEY + AMPLITUDE_SECRET_KEY): event names + descriptions.
  3. Segment Public API tracking plans (SEGMENT_API_TOKEN): planned events and their properties.
"""
from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request

from ..config import settings
from ..guards import Denied, safe_regex


def _http_json(url: str, headers: dict) -> dict:
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raise Denied(f"{url.split('/')[2]} {exc.code}: {exc.read().decode(errors='replace')[:200]}") from exc
    except urllib.error.URLError as exc:
        raise Denied(f"{url.split('/')[2]} unreachable: {exc.reason}") from exc


class Events:
    _amp_cache: list[dict] | None = None
    _seg_cache: list[dict] | None = None

    def __init__(self, warehouse):
        self.wh = warehouse

    def configured(self) -> dict:
        return {"segment_warehouse": True, "amplitude": bool(settings.amplitude_api_key and settings.amplitude_secret),
                "segment_api": bool(settings.segment_token)}

    def search(self, pattern: str, prod_only: bool = True) -> dict:
        pat = safe_regex(pattern)
        rx = re.compile(pat, re.I)
        out = {"warehouse": [], "amplitude": [], "segment_plan": [], "searched": [], "notes": [], "sql": None,
               "bytes": 0}

        res = self.wh.find_tables(pat)
        out["sql"], out["bytes"] = res.sql, res.bytes_billed
        out["searched"].append("Segment warehouse tables in BigQuery")
        for r in res.rows:
            ds = r["dataset"]
            if not ds.startswith("sg_") or r["table"] in {"tracks", "pages", "identifies", "screens", "users"}:
                continue
            if prod_only and "_prod" not in ds and ds != "sg_server_events":
                continue
            out["warehouse"].append({"source": ds, "event": r["table"], "ref": f"{ds}.{r['table']}"})

        if settings.amplitude_api_key and settings.amplitude_secret:
            out["searched"].append("Amplitude taxonomy")
            try:
                out["amplitude"] = [e for e in self._amplitude() if rx.search(e["event"])][:40]
            except Denied as exc:
                out["notes"].append(str(exc))
        else:
            out["notes"].append("Amplitude taxonomy not configured (AMPLITUDE_API_KEY/SECRET_KEY) — skipped")

        if settings.segment_token:
            out["searched"].append("Segment tracking plans")
            try:
                out["segment_plan"] = [e for e in self._segment_plan() if rx.search(e["event"])][:40]
            except Denied as exc:
                out["notes"].append(str(exc))
        else:
            out["notes"].append("Segment Public API not configured (SEGMENT_API_TOKEN) — skipped")
        return out

    def _amplitude(self) -> list[dict]:
        if Events._amp_cache is None:
            host = "analytics.eu.amplitude.com" if settings.amplitude_region == "eu" else "amplitude.com"
            auth = base64.b64encode(f"{settings.amplitude_api_key}:{settings.amplitude_secret}".encode()).decode()
            data = _http_json(f"https://{host}/api/2/taxonomy/event", {"Authorization": f"Basic {auth}"})
            Events._amp_cache = [{"event": e.get("event_type", ""), "category": (e.get("category") or {}).get("name")
                                  if isinstance(e.get("category"), dict) else e.get("category"),
                                  "description": e.get("description")} for e in data.get("data", [])]
        return Events._amp_cache

    def _segment_plan(self) -> list[dict]:
        if Events._seg_cache is None:
            h = {"Authorization": f"Bearer {settings.segment_token}", "Accept": "application/vnd.segment.v1+json"}
            plans = _http_json("https://api.segmentapis.com/tracking-plans", h).get("data", {}).get("trackingPlans", [])
            events = []
            for plan in plans[:20]:
                rules = _http_json(f"https://api.segmentapis.com/tracking-plans/{plan['id']}/rules", h)
                for rule in rules.get("data", {}).get("rules", []):
                    if rule.get("type") == "TRACK":
                        props = list(((rule.get("jsonSchema") or {}).get("properties", {}).get("properties", {})
                                      .get("properties", {}) or {}).keys())
                        events.append({"event": rule.get("key", ""), "plan": plan.get("name"), "properties": props[:30]})
            Events._seg_cache = events
        return Events._seg_cache
