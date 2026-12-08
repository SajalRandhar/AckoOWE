"""Adapters return minimal, case-correlated evidence for an approved milestone."""
import http.client
import json
import os
import re
import shlex
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.error import URLError

from .policy import instant, stamp


class ProbeError(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def case_ref(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("case_ref must be a 64-character lowercase hex pseudonym")
    return value


class NodeAPIs:
    def __init__(self, policy, bindings, *, only=None):
        self.bindings = {}
        self.http = build_opener(NoRedirect())
        keys = set(policy.probes.values()) | set(policy.closed_probes.values())
        if policy.start_node_api:
            keys.add(policy.start_node_api)
        if only is not None:
            if only not in keys:
                raise ValueError(f"status binding is outside the approved policy: {only}")
            keys = {only}
        for key in keys:
            binding = bindings.get(key)
            if not isinstance(binding, dict):
                raise ValueError(f"missing status binding: {key}")
            url = urlsplit(binding["url"])
            if (url.scheme != "https" or not url.hostname or url.username is not None
                    or url.password is not None or url.query or url.fragment
                    or binding.get("side_effect_free_verified") is not True
                    or binding.get("method") != "GET"):
                raise ValueError(f"unverified status binding: {key}")
            token = os.environ[binding["token_env"]] if binding.get("token_env") else None
            self.bindings[key] = (url.geturl(), token)

    def __call__(self, key, ref):
        return self.read(key, {"case_ref": ref})

    def starts(self, policy, cursor):
        query = {"journey_name": policy.journey, "version": policy.version, "node_id": policy.start}
        if cursor is not None:
            query["cursor"] = cursor
        return self.read(policy.start_node_api, query)

    def read(self, key, query):
        url, token = self.bindings[key]
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        request = Request(url + "?" + urlencode(query), headers=headers)
        try:
            with self.http.open(request, timeout=5) as response:
                body = response.read(65537)
                if len(body) > 65536:
                    raise ProbeError("oversized response")
                return json.loads(body)
        except (URLError, OSError, http.client.HTTPException, ValueError) as exc:
            raise ProbeError(f"unavailable or invalid response: {key}") from exc


def observation(raw, node, ref, started, now, freshness):
    if not isinstance(raw, dict) or raw.get("case_ref") != ref or raw.get("node_id") != node:
        raise ProbeError("uncorrelated evidence")
    checked = instant(raw["observed_at"])
    if checked > now or (now - checked).total_seconds() > freshness:
        raise ProbeError("stale or future evidence")
    state = raw["state"]
    at = None
    if state == "reached":
        at = instant(raw["reached_at"])
        if not started <= at <= checked:
            raise ProbeError("invalid occurrence time")
    elif state not in {"pending", "not_applicable"} or raw.get("reached_at") is not None:
        raise ProbeError("ambiguous evidence")
    return {"state": state, "observed_at": stamp(checked), "reached_at": stamp(at) if at else None}


def check_probe(policy, bindings, node, instance, clock):
    """Check one approved Analyst status binding and return a reusable curl on success."""
    key = {**policy.closed_probes, **policy.probes}.get(node)
    if key is None:
        raise ProbeError("choose a milestone with an approved case-status binding")
    ref = case_ref(instance["case_ref"])
    start = instant(instance["started_at"])
    if start > clock():
        raise ProbeError("case starts in the future")
    probe = NodeAPIs(policy, bindings, only=key)
    token_env = bindings[key].get("token_env")
    if token_env and not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", token_env):
        raise ProbeError("invalid credential environment variable name")
    item = observation(probe(key, ref), node, ref, start, clock(), policy.freshness)
    url, _ = probe.bindings[key]
    parts = ['curl --fail --silent --show-error --retry 0 --max-time 5 --get',
             "-H 'Accept: application/json'"]
    if token_env:
        parts.append('-H "Authorization: Bearer ${' + token_env + ':?Set approved token}"')
    parts.extend(['--data-urlencode "case_ref=${OWE_CASE_REF:?Set approved case reference}"',
                  shlex.quote(url)])
    return {"node_id": node, "node_api": key, **item, "curl": " ".join(parts)}
