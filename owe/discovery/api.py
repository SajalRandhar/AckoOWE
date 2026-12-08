"""HTTP routes for Ask OWE, the Casebook and the Source Atlas, mounted into owe/server.py under /api/dx/."""
from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import atlas, llm
from .casebook import Casebook
from .config import settings
from .discovery import Runner
from ..skills.journey_mapping import validity

PACK = Path(__file__).resolve().parents[1] / "context" / "sources.json"
BOOK: Casebook | None = None
RUNNING: dict[str, threading.Thread] = {}
_boot = threading.Lock()


def boot(engine=None) -> None:
    """Load the Casebook, seed the Atlas from the knowledge pack, and list discovery tools in the platform toolkit."""
    global BOOK
    with _boot:
        if BOOK is None:
            BOOK = Casebook()
            atlas.seed_from_pack(PACK)
    if engine is not None:
        register_tools(engine.toolkit)


def register_tools(toolkit) -> None:
    docs = {
        "atlas.read": "Search the Source Atlas (persistent catalog of verified sources). Free.",
        "warehouse.metadata": "BigQuery metadata: name/column search (region INFORMATION_SCHEMA, ~10 MB), describe, row counts.",
        "warehouse.aggregate": "Partition-filtered, dry-run-first aggregates: status vocabularies and freshness. No PII.",
        "warehouse.usage": "Readers and queries per table over 7 days (JOBS_BY_PROJECT), once per case, capped.",
        "events.catalog": "Segment warehouse events (sg_*_prod), Amplitude taxonomy, Segment tracking plans; daily volumes.",
        "git.read": "Read-only code search and file reads (local clones and/or GitHub org).",
        "sourcemap.write": "Record a state → source binding or a gap on the case and in the Source Atlas.",
        "reporter.ask": "Ask the reporter a non-blocking question in the case.",
        "model.complete": "Model call through the selected provider (Bifrost).",
    }
    for name, doc in docs.items():
        if name not in toolkit.tools:
            toolkit.register(name, lambda *a, **k: None, side_effect=(name == "sourcemap.write"), doc=doc + " (owe/discovery)")


def whoami() -> str:
    if os.environ.get("OWE_USER"):
        return os.environ["OWE_USER"]
    try:
        out = subprocess.run(["git", "config", "user.email"], capture_output=True, text=True, timeout=3)
        if out.stdout.strip():
            return out.stdout.strip()
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return os.environ.get("USER", "local user")


def running(cid: str) -> bool:
    t = RUNNING.get(cid)
    return bool(t and t.is_alive())


def _start(case, phase, engine):
    RUNNING[case.id] = Runner(case, case.data.get("model"), engine).start(phase)


def health() -> dict:
    from .connectors.bigquery import _Token
    from .connectors.code import Code
    from .connectors.events import Events
    out = {"user": whoami(), "atlas": atlas.stats(), "llm": llm.health(), "demo": settings.demo,
           "mode": "demo fixtures" if settings.demo else "live"}
    if settings.demo:
        out["bigquery"] = {"ok": True, "mode": "demo fixtures", "project": settings.bq_project,
                           "note": "Run `gcloud auth login` and restart for live BigQuery (or set OWE_DISCOVERY_MODE=live)."}
    else:
        try:
            _Token.get()
            out["bigquery"] = {"ok": True, "mode": "live", "project": settings.bq_project, "location": settings.bq_location}
        except Exception as exc:
            out["bigquery"] = {"ok": False, "error": str(exc)[:300]}
    if settings.demo:
        from .demo import DemoCode
        code = DemoCode().configured()
    else:
        code = Code().configured()
    out["code"] = {"ok": bool(code["local_dirs"] or code["github"]), **code}
    out["events"] = {"ok": True, **Events(None).configured()}
    return out


def lineage() -> dict:
    entries = atlas.all_entries()
    journeys = []
    jdir = atlas.ATLAS_DIR / "journeys"
    if jdir.exists():
        for p in sorted(jdir.rglob("*.json")):
            try:
                journeys.append(json.loads(p.read_text()))
            except json.JSONDecodeError:
                pass
    cases = {c["id"]: c for c in BOOK.list()}
    tags: dict[str, int] = {}
    for e in entries:
        for t in e.get("tags", []):
            tags[t] = tags.get(t, 0) + 1
    out = []
    for e in entries:
        refs = [{"journey": j.get("journey"), "lob": j.get("lob"), "state": st, "status": b.get("status")}
                for j in journeys for st, b in j.get("states", {}).items()
                if any(s.get("ref") == e["ref"] for s in b.get("sources", []))]
        cids = e.get("provenance", {}).get("cases", [])
        hld = ["Source discovery"] + (["Journey Mapping Agent"] if e.get("proves") else []) + \
              (["State machine (proof)"] if any(p.get("state") for p in e.get("proves", [])) else [])
        out.append({**atlas.summarize(e), "journeys": refs, "usage": e.get("usage", {}), "modules": hld,
                    "case_refs": [{"id": c, "title": cases[c]["title"], "status": cases[c]["status"]} for c in cids if c in cases]})
    return {"sources": out, "tags": dict(sorted(tags.items(), key=lambda x: -x[1])), "stats": atlas.stats(),
            "dir": str(atlas.ATLAS_DIR),
            "journeys": [{"lob": j.get("lob"), "journey": j.get("journey"), "updated": j.get("updated"), "cases": j.get("cases", []),
                          "states": {k: {"status": v.get("status"), "sources": [s.get("ref") for s in v.get("sources", [])]}
                                     for k, v in j.get("states", {}).items()}} for j in journeys]}


def send_to_mapping(case, engine) -> dict:
    """Hand the case to the Journey Mapping Agent through the unchanged HLD path (engine.discover)."""
    p = case.data.get("problem") or {}
    h = case.data.get("handoff") or {}
    draft = engine.discover(p.get("statement") or p.get("title"), handoff=h)
    bindings = h.get("states", {})
    with engine.lock:
        matched = 0
        for st in draft["states"]:
            b = bindings.get(st["id"])
            if b and b.get("sources"):
                st["live_sources"] = b["sources"]
                st["validity"] = validity.assess(st)  # case sources bound after the draft: recompute the verdict
                matched += 1
        draft["discovery"] = {"case": case.id, "title": p.get("title"), "decision": h.get("decision"),
                              "states": len(bindings), "matched": matched,
                              "proven": sum(1 for b in bindings.values() if b.get("status") == "proven")}
        engine.save()
    case.data["modules"]["journey_mapping"] = {"status": "done", "decision": draft.get("decision"),
                                               "note": f"draft with {len(draft['states'])} states; {matched} use this case's sources"}
    case.emit("module", name="journey_mapping", status="done", decision=draft.get("decision"), matched=matched)
    case.save()
    return {"ok": True, "decision": draft.get("decision"), "states": len(draft["states"]), "matched": matched}


# ---------------------------------------------------------------------------------------------
def _json(h, obj, code=200):
    body = json.dumps(obj, default=str).encode()
    h.send_response(code)
    h.send_header("Content-Type", "application/json")
    h.send_header("Cache-Control", "no-store")
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)
    return True


def _stream(h, case, after: int):
    h.send_response(200)
    h.send_header("Content-Type", "text/event-stream")
    h.send_header("Cache-Control", "no-store")
    h.end_headers()
    sent = after
    try:
        while True:
            evs = case.wait_events(sent, timeout=15)
            if evs:
                for ev in evs:
                    h.wfile.write(f"id: {ev['seq']}\ndata: {json.dumps(ev, default=str)}\n\n".encode())
                sent = evs[-1]["seq"]
            else:
                h.wfile.write(b": keep-alive\n\n")
            h.wfile.flush()
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass
    return True


def handle(h, method: str) -> bool:
    """Returns True when the request was an /api/dx/ route."""
    u = urlparse(h.path)
    if not u.path.startswith("/api/dx/"):
        return False
    boot()
    engine = type(h).engine
    parts = [x for x in u.path.split("/") if x][2:]       # after api/dx
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    b = {}
    if method == "POST":
        n = int(h.headers.get("Content-Length") or 0)
        try:
            b = json.loads(h.rfile.read(n) or b"{}") if n else {}
        except json.JSONDecodeError:
            b = {}
    try:
        return _route(h, method, parts, q, b, engine)
    except (KeyError, ValueError, PermissionError, llm.LLMError) as exc:
        return _json(h, {"error": str(exc)}, 400)
    except Exception as exc:  # any other failure must still answer with JSON, or the UI hangs silently
        import sys, traceback
        traceback.print_exc(file=sys.stderr)
        return _json(h, {"error": f"{type(exc).__name__}: {exc}"}, 500)


def _route(h, method, parts, q, b, engine):
    head = parts[0] if parts else ""
    if method == "GET":
        if head == "health":
            return _json(h, health())
        if head == "models":
            return _json(h, llm.catalog())
        if head == "voc":
            from . import voc
            return _json(h, voc.insights(refresh=q.get("refresh") == "1", days=int(q.get("days") or 14), day=q.get("day") or None))
        if head == "cases" and len(parts) == 1:
            items = BOOK.list()
            for i in items:
                i["running"] = running(i["id"])
            return _json(h, {"cases": items})
        if head == "cases":
            case = BOOK.get(parts[1]) or (_ for _ in ()).throw(KeyError("case not found"))
            if len(parts) == 2:
                return _json(h, {**case.data, "running": running(case.id), "events": len(case.events)})
            if parts[2] == "stream":
                return _stream(h, case, int(q.get("after", 0)))
            if parts[2] == "handoff":
                return _json(h, case.data.get("handoff") or {"error": "no hand-off yet"})
        if head == "atlas" and len(parts) == 1:
            terms = q.get("q", "").split()
            entries = atlas.search(terms, limit=300) if terms else [atlas.summarize(e) for e in atlas.all_entries()]
            return _json(h, {"entries": entries, "stats": atlas.stats()})
        if head == "atlas" and parts[1] == "lineage":
            return _json(h, lineage())
        if head == "atlas" and parts[1] == "entry":
            kind, _, ref = q.get("id", "").partition(":")
            e = atlas.load(kind, ref)
            if not e:
                return _json(h, {"error": "not found"}, 404)
            e["case_titles"] = {c: BOOK.get(c).summary()["title"] for c in e.get("provenance", {}).get("cases", []) if BOOK.get(c)}
            e["freshness"] = atlas.freshness(e)
            return _json(h, e)
        return _json(h, {"error": "unknown endpoint"}, 404)

    # POST
    if head == "connect":
        return _json(h, llm.connect(b.get("key", ""), b.get("email", "")))
    if head == "models" and parts[1:] == ["check"]:
        return _json(h, llm.check_model(b["model"]))
    if head == "models" and parts[1:] == ["default"]:
        return _json(h, llm.set_default(b.get("provider", "bifrost"), b["model"]))
    if head == "atlas" and parts[1:] == ["comment"]:
        return _json(h, atlas.summarize(atlas.comment(b["id"], b["text"], b.get("by") or whoami())))
    if head == "atlas" and parts[1:] == ["status"]:
        e = atlas.set_status(b["id"], b["status"], b.get("by") or whoami(), b.get("reason", ""))
        if engine and b["status"] in ("endorsed", "deprecated"):
            with engine.lock:
                engine.ledger.human(engine.now, f"{b.get('by') or whoami()} · Atlas", kind="approval",
                                    title=f"{b['status'].title()} source {e['ref']}", summary=b.get("reason") or "",
                                    subject=dict(type="source", id=e["id"]), reasoning=[], evidence=[],
                                    confidence=None, alternatives=[], policy=["People endorse or retire Atlas sources; agents cannot downgrade an endorsement."],
                                    outcome=b["status"], tool_calls=[])
        return _json(h, atlas.summarize(e))
    if head == "cases" and len(parts) == 1:
        text = (b.get("message") or "").strip()
        if not text:
            raise ValueError("Describe the problem.")
        sel = {"provider": b.get("provider") or "bifrost", "model": b.get("model") or llm.default_model()}
        try:
            sel = llm.validate_selection(sel["provider"], sel["model"])
        except ValueError:
            if llm.health()["ok"]:
                raise                       # gateway up and the pair is wrong: refuse
        case = BOOK.create(text, reporter=b.get("reporter") or whoami())
        case.data.update(provider=sel["provider"], model=sel["model"])
        if isinstance(b.get("voc"), dict):   # the Voice of Customer pain point this case started from
            case.data["voc"] = {k: b["voc"].get(k) for k in ("id", "rank", "lob", "journey", "type", "reason", "tickets", "day")}
        case.save()
        case.emit("message", role="user", text=text, by=case.data["reporter"])
        _start(case, "intake", engine)
        return _json(h, {"id": case.id})
    if head == "cases":
        case = BOOK.get(parts[1]) or (_ for _ in ()).throw(KeyError("case not found"))
        action = parts[2] if len(parts) > 2 else ""
        if action == "message":
            text = (b.get("text") or "").strip()
            if not text:
                raise ValueError("empty message")
            qi = b.get("answers")
            if qi is not None and 0 <= int(qi) < len(case.data["questions"]):
                case.data["questions"][int(qi)].update(answered=True, answer=text)
                text = f"(answer to: {case.data['questions'][int(qi)]['question']}) {text}"
            case.data["messages"].append({"role": "user", "text": text, "at": case.data.get("updated")})
            case.emit("message", role="user", text=text, by=whoami())
            if b.get("model"):
                case.data["model"] = llm.validate_selection(b.get("provider") or "bifrost", b["model"])["model"]
            case.save()
            if running(case.id):
                case.inbox.append(text)
                return _json(h, {"ok": True, "delivered": "to running agent"})
            _start(case, "continue", engine)
            return _json(h, {"ok": True, "delivered": "new discovery pass"})
        if action == "stop":
            case.stop_requested = True
            return _json(h, {"ok": True})
        if action == "pin":
            case.data["pinned"] = not case.data.get("pinned")
            case.save()
            return _json(h, {"pinned": case.data["pinned"]})
        if action == "archive":
            return _json(h, {"ok": BOOK.delete(case.id)})
        if action == "journey":
            if not case.data.get("handoff"):
                raise ValueError("Discovery has not handed off yet.")
            return _json(h, send_to_mapping(case, engine))
    return _json(h, {"error": "unknown endpoint"}, 404)
