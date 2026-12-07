"""Source Discovery agent and case orchestration — the HLD's first box, "Design and publish → Source discovery".

Ask OWE (Brief skill) ──auto──▶ Source Discovery skill v2 (tool loop, fully traced) ──▶ Journey Mapping Agent
                                                                                      (engine.discover, unchanged)
Both skills run under the platform skill runtime rules: tools are granted by SKILL.md and checked on every
call, refusals are written to the decision ledger, and each module ends with a ledger decision.

Everything the agent does is an event in the case log: its narration, each tool call with the
stated reason *before* it runs, the exact SQL / request, the result, bytes billed, Atlas hits,
and guardrail refusals. The UI renders that log live.
"""
from __future__ import annotations

import json
import threading
import time
import traceback

from . import atlas, intake, llm
from .config import settings
from .connectors.bigquery import Warehouse
from .connectors.code import Code
from .connectors.events import Events
from .guards import Denied, human_bytes
from .tools import GRANTS, SCHEMAS, TOOL_LABELS, ToolContext, run_tool


def _skills():
    from owe.skillkit import load_skills
    return load_skills()

SYSTEM = """You are OWE's Source Discovery agent at ACKO. Given a problem card, find the PRODUCTION sources
that prove where each customer is in the journey, so a Journey Mapping agent can build a state machine
that advances customers only on proof.

Method: GitHub first. Code names the tables; the warehouse proves them; only code-linked tables are
ever billed. Sources, best first: code (where a state is written or emitted — the entry point) >
backend system-of-record tables (silver/gold) > Segment frontend events (what the customer saw/tapped).

Method steps:
1. set_plan (3-8 steps). Keep it updated with update_plan as you go.
2. atlas_search first: earlier cases may already have verified sources. Reuse fresh ones; re-verify stale.
3. code_search / code_read first: find where each journey state is written or emitted, and mine the
   warehouse tables the code links (project.dataset.table in SQL, state->table maps). Warehouse steps
   below run ONLY on tables linked in code — that is the cost control; do not scan catalogs for states
   the code does not name.
4. For the code-linked tables, search the warehouse by table name and by column name
   (status/state/timestamp columns) to resolve the dataset and confirm the binding. Prefer *_silver
   and *_gold datasets in prod; treat bronze, Stage and copies as lineage hints, not proof.
5. Describe the best candidates: key to the customer/order, partition column, status and time columns.
6. Profile status columns to learn the real vocabulary (e.g. which value means 'issued').
7. Find frontend events for customer-facing steps; check their daily volume (look for drops).
8. record_source for every state you can prove (exact condition + join key + confidence + cited steps);
   record_gap for every state you cannot — including states with no code-linked table: never guess a
   table from the catalog. Call warehouse_table_usage once at the end on your top tables.
9. finish with a summary.

Rules: read-only; never sample PII (tools refuse); cite trace step numbers as evidence; state
uncertainty honestly; if a connector is not configured, say so and continue with the others.
Before each tool call write one short sentence of reasoning (it is shown live to the user). Be efficient:
about 15-30 tool calls. Budget: {budget} of BigQuery bytes for this case."""


def _deps(case):
    if settings.demo:
        from .demo import DemoBackend, DemoCode
        wh = Warehouse(DemoBackend())
        code = DemoCode()
    else:
        wh, code = Warehouse(), Code()
    return wh, code, Events(wh)


def _preview(obj, limit=7000) -> str:
    s = json.dumps(obj, default=str)
    return s if len(s) <= limit else s[:limit] + f'... [truncated {len(s) - limit} chars]'


class Runner:
    """Runs one module pass for a case on a background thread."""

    def __init__(self, case, model: str | None = None, engine=None):
        self.case = case
        self.model = model or case.data.get("model") or llm.default_model()
        self.engine = engine
        skills = _skills()
        self.skill, self.brief_skill = skills.get("source-discovery"), skills.get("brief")
        case.data["skill"] = {"name": self.skill.name, "version": self.skill.version} if self.skill else None
        self.wh, self.code, self.events = _deps(case)
        self.ctx = ToolContext(case, self.wh, self.code, self.events)
        self.calls: list[dict] = []

    # -- ledger (shared with the rest of the platform) ------------------------------------
    def _ledger(self, skill, **rec) -> str | None:
        if not self.engine:
            return None
        with self.engine.lock:
            item = self.engine.ledger.record(skill, self.engine.now, **rec)
            self.engine.log("discovery", item["title"], item["id"])
        self.case.data.setdefault("decisions", []).append(item["id"])
        return item["id"]

    # -- lifecycle ------------------------------------------------------------------------
    def start(self, phase: str = "intake") -> threading.Thread:
        t = threading.Thread(target=self._safe, args=(phase,), daemon=True, name=f"case-{self.case.id}")
        t.start()
        return t

    def _safe(self, phase: str):
        try:
            if phase == "intake":
                self.intake()
            self.discover(continuation=(phase == "continue"))
        except Exception as exc:  # surfaced in the trace, never swallowed
            self.case.emit("error", text=f"{type(exc).__name__}: {exc}", detail=traceback.format_exc()[-2000:])
            self._module("discovery", "failed")
            self.case.data["status"] = "failed"
            self.case.save()

    def _module(self, name: str, status: str, **extra):
        mods = self.case.data.setdefault("modules", {})
        m = mods.setdefault(name, {})
        m.update(status=status, **extra)
        if status == "running":
            m["started"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        else:
            m["ended"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.case.emit("module", name=name, status=status, **extra)
        self.case.save()

    # -- intake ---------------------------------------------------------------------------
    def intake(self):
        case = self.case
        self._module("intake", "running")
        msgs = case.data["messages"]
        try:
            card, meta = intake.capture(msgs, self.model)
            case.data["stats"]["llm_calls"] += 1
            case.data["stats"]["tokens"] += int(meta["usage"].get("total_tokens", 0) or 0)
        except llm.LLMError as exc:
            case.emit("notice", level="warn", text=f"AI gateway unavailable, using rule-based intake. {exc}")
            card, meta = intake.capture_rules(msgs)
        if case.data.get("voc"):
            card = intake.apply_voc(card, case.data["voc"], meta["mode"])
        case.data["problem"] = card
        case.data["questions"] = [{"question": q["question"], "why": q.get("why"), "blocking": False,
                                   "answered": False, "step": None} for q in card.get("open_questions", [])]
        case.data["messages"].append({"role": "assistant", "text": card.get("reply", ""), "at": _now()})
        case.data["mode"] = meta["mode"]
        did = self._ledger(self.brief_skill, kind="brief", title=f"Brief: {card.get('title')}",
                           summary=card.get("statement", ""), subject=dict(type="case", id=case.id),
                           reasoning=[f"Said: {x}" for x in card.get("said", [])][:4] +
                                     [f"Inferred: {x}" for x in card.get("inferred", [])][:4],
                           evidence=[dict(type="state", label=s["state"], ref=s.get("meaning")) for s in card["journey_states"]][:10],
                           confidence=card.get("confidence"), alternatives=[], outcome="captured",
                           policy=["The reporter's words are kept separate from inferences."],
                           tool_calls=[dict(tool="model.complete", allowed=True, side_effect=False,
                                            args=[self.model if meta["mode"] == "llm" else "rules"])])
        case.emit("problem", card=card, mode=meta["mode"], ms=meta.get("ms"), decision=did)
        case.emit("message", role="assistant", text=card.get("reply", ""), module="intake")
        self._module("intake", "done", mode=meta["mode"])

    # -- discovery ------------------------------------------------------------------------
    def discover(self, continuation: bool = False):
        case = self.case
        case.data["status"] = "discovering"
        case.data["stats"]["started_at"] = case.data["stats"].get("started_at") or time.time()
        self._module("discovery", "running", model=self.model)
        try:
            llm.chat([{"role": "user", "content": "ok"}], max_tokens=1, model=self.model) if case.data.get("mode") != "rules" else None
            use_llm = case.data.get("mode") != "rules"
        except llm.LLMError as exc:
            case.emit("notice", level="warn", text=f"AI gateway unavailable, running rule-based discovery. {exc}")
            use_llm = False
        if use_llm:
            self._agent_loop(continuation)
        else:
            from .fallback import run_rules
            run_rules(self)
        self._handoff()

    def call_tool(self, name: str, args: dict, why: str | None = None) -> tuple[dict, bool]:
        """Execute one tool with full tracing. Returns (result_for_model, ok)."""
        case = self.case
        grant = GRANTS.get(name, name)
        ev = case.emit("tool", name=name, label=TOOL_LABELS.get(name, name), why=why or args.get("why", ""),
                       args={k: v for k, v in args.items() if k != "why"}, status="running", grant=grant)
        t0 = time.time()
        try:
            if self.skill and grant and grant not in self.skill.tools:
                self.calls.append(dict(tool=grant, allowed=False))
                if self.engine:
                    with self.engine.lock:
                        self.engine.ledger.denied(self.skill, grant, self.engine.now)
                raise Denied(f"{self.skill.ref} is not granted tool {grant!r} (see its SKILL.md)")
            if grant:
                self.calls.append(dict(tool=grant, allowed=True, side_effect=False,
                                       args=[str(v)[:80] for k, v in args.items() if k != "why"][:3]))
            result, display = run_tool(self.ctx, name, args, ev["seq"])
            ms = int((time.time() - t0) * 1000)
            cost = (display.get("cost") or {}).get("bytes", 0) or 0
            stats = case.data["stats"]
            stats["tool_calls"] += 1
            stats["bytes_billed"] += cost
            stats["bytes_saved"] = stats.get("bytes_saved", 0) + ((display.get("cost") or {}).get("saved", 0) or 0)
            if display.get("origin"):
                bo = stats.setdefault("by_origin", {})
                bo[display["origin"]] = bo.get(display["origin"], 0) + 1
            case.update_event(ev["seq"], status="ok", ms=ms, display=display)
            if name in {"record_source", "record_gap", "ask_user", "set_plan", "update_plan"}:
                case.emit(name, **display)
            case.save()
            return {"step": ev["seq"], **result}, True
        except Denied as exc:
            case.data["stats"]["tool_calls"] += 1
            case.data["stats"]["denied"] = case.data["stats"].get("denied", 0) + 1
            case.update_event(ev["seq"], status="denied", ms=int((time.time() - t0) * 1000), error=str(exc))
            return {"step": ev["seq"], "error": str(exc), "denied_by_guardrail": True}, False
        except Exception as exc:
            case.update_event(ev["seq"], status="error", ms=int((time.time() - t0) * 1000),
                              error=f"{type(exc).__name__}: {exc}")
            return {"step": ev["seq"], "error": f"{type(exc).__name__}: {exc}"}, False

    def _agent_loop(self, continuation: bool):
        case = self.case
        p = case.data["problem"]
        sys = SYSTEM.format(budget=human_bytes(settings.bq_max_bytes_per_case))
        conn = {"code": self.code.configured() if hasattr(self.code, "configured") else {},
                "events": self.events.configured(), "atlas": atlas.stats()}
        intro = ("PROBLEM CARD\n" + json.dumps(p, indent=1) + "\n\nCONNECTORS\n" + json.dumps(conn) +
                 "\n\nREPORTER MESSAGES\n" + "\n".join(f"- {m['text']}" for m in case.data["messages"] if m["role"] == "user"))
        if continuation:
            intro += ("\n\nTHIS IS A CONTINUATION. Already recorded sources:\n" + _preview(case.data["source_map"], 4000) +
                      "\nGaps:\n" + _preview(case.data["gaps"], 2000) +
                      "\nFocus on the reporter's latest message; do not repeat finished work.")
        messages = [{"role": "system", "content": sys}, {"role": "user", "content": intro}]
        finished = False
        for step in range(settings.max_steps):
            if case.stop_requested:
                case.emit("notice", level="info", text="Stopped by the reporter.")
                break
            while case.inbox:
                note = case.inbox.pop(0)
                messages.append({"role": "user", "content": f"Reporter says: {note}"})
                case.emit("notice", level="info", text="Your message was passed to the agent.")
            _compact(messages)
            r = llm.chat(messages, tools=SCHEMAS, max_tokens=3000, model=self.model)
            case.data["stats"]["llm_calls"] += 1
            case.data["stats"]["tokens"] += int((r["usage"] or {}).get("total_tokens", 0) or 0)
            case.emit("llm", ms=r["ms"], tokens=(r["usage"] or {}).get("total_tokens"), model=self.model)
            if r["content"].strip():
                case.emit("narration", text=r["content"].strip())
            if not r["tool_calls"]:
                if step < settings.max_steps - 1 and not finished:
                    messages.append({"role": "assistant", "content": r["content"] or "(no tool call)"})
                    messages.append({"role": "user", "content": "Continue with a tool call, or call finish."})
                    continue
                break
            messages.append({"role": "assistant", "content": r["content"] or None, "tool_calls": [
                {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                for c in r["tool_calls"]]})
            for c in r["tool_calls"]:
                result, _ = self.call_tool(c["name"], c["arguments"])
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": _preview(result)})
                if c["name"] == "finish":
                    finished = True
                    case.data["summary"] = c["arguments"].get("summary")
                    case.data["next_steps"] = c["arguments"].get("next_steps", [])
                    case.emit("message", role="assistant", text=c["arguments"].get("summary", ""), module="discovery")
            if finished:
                break
        else:
            case.emit("notice", level="warn", text=f"Reached the step limit ({settings.max_steps}); wrapping up.")

    # -- hand-off -------------------------------------------------------------------------
    def _handoff(self):
        case = self.case
        p = case.data.get("problem") or {}
        states = [s["state"] for s in p.get("journey_states", [])]
        for s in case.data["source_map"] + case.data["gaps"]:
            if s["state"] not in states:
                states.append(s["state"])
        bindings = {}
        for st in states:
            srcs = sorted([s for s in case.data["source_map"] if s["state"] == st], key=lambda s: -s["confidence"])
            gap = next((g for g in case.data["gaps"] if g["state"] == st), None)
            status = "proven" if srcs and srcs[0]["confidence"] >= 0.7 else "partial" if srcs else "gap"
            bindings[st] = {"status": status, "sources": [{k: s.get(k) for k in ("kind", "ref", "how", "key", "confidence")}
                                                          for s in srcs], "gap": gap}
        handoff = {"case": case.id, "problem": {k: p.get(k) for k in ("title", "statement", "lob", "journey",
                                                                      "stuck_step", "hypotheses")},
                   "states": bindings, "summary": case.data.get("summary"), "next_steps": case.data.get("next_steps", []),
                   "stats": case.data["stats"], "generated": _now(), "for_module": "journey-mapping"}
        case.data["handoff"] = handoff
        (case.dir / "handoff.json").write_text(json.dumps(handoff, indent=2, default=str))
        try:
            path = atlas.save_journey(p.get("lob") or "unknown", p.get("journey") or p.get("title") or case.id,
                                      {k: {"status": v["status"], "sources": v["sources"]} for k, v in bindings.items()},
                                      case.id)
            handoff["atlas_journey"] = str(path)
        except OSError:
            pass
        proven = sum(1 for b in bindings.values() if b["status"] == "proven")
        case.data["stats"]["ended_at"] = time.time()
        st = case.data["stats"]
        confs = [s["confidence"] for s in case.data["source_map"]]
        handoff["decision"] = self._ledger(
            self.skill, kind="sources", title=f"Discovery: proved {proven} of {len(bindings)} states · {p.get('title', case.id)}",
            summary=case.data.get("summary") or f"{proven} of {len(bindings)} journey states have a production proof source.",
            subject=dict(type="case", id=case.id),
            reasoning=[f"{len(case.data['source_map'])} source bindings, {len(case.data['gaps'])} gaps.",
                       f"{st.get('tool_calls', 0)} steps; origins {st.get('by_origin', {})}.",
                       f"BigQuery billed {human_bytes(st.get('bytes_billed'))}; reused answers saved {human_bytes(st.get('bytes_saved'))}."],
            evidence=[dict(type="source", label=s["state"], ref=s["ref"]) for s in case.data["source_map"]][:12],
            confidence=round(sum(confs) / len(confs), 2) if confs else None,
            alternatives=[f"{g['state']}: {g.get('missing')}" for g in case.data["gaps"]][:6],
            policy=list(self.skill.guardrails)[:3] if self.skill else [], outcome="handoff",
            tool_calls=self.calls[-60:])
        case.data["status"] = "ready" if not case.stop_requested else "stopped"
        case.emit("handoff", handoff=handoff, proven=proven, total=len(bindings))
        self._module("discovery", "done" if not case.stop_requested else "stopped",
                     proven=proven, states=len(bindings), bytes=case.data["stats"]["bytes_billed"])
        case.data["modules"].setdefault("journey_mapping", {"status": "waiting", "note": "hand-off ready for the Journey Mapping Agent"})
        case.stop_requested = False
        case.save()


def _compact(messages: list[dict], keep_recent: int = 14):
    """Shrink old tool results so long investigations stay inside the context window."""
    tool_idx = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
    for i in tool_idx[:-keep_recent]:
        c = messages[i]["content"]
        if len(c) > 900:
            messages[i]["content"] = c[:900] + " ...[older result compacted; re-run the tool if needed]"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
