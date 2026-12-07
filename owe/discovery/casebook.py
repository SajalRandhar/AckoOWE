"""Casebook: the history of every problem brought to OWE.

A case is one problem, from the reporter's first words to the hand-off. It holds the
conversation, the structured problem card, and an append-only event log of everything each
module did (intake, discovery, and later journey mapping, recovery...). The UI's history
sidebar and the live trace both read from here.

    .data/casebook/<case_id>/case.json     current state (problem card, status, modules, source map)
    .data/casebook/<case_id>/events.jsonl  append-only trace, replayable
"""
from __future__ import annotations

import json
import secrets
import threading
import time
from pathlib import Path

from .config import DATA_DIR

BOOK = DATA_DIR / "casebook"


def _iso(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts or time.time()))


class Case:
    def __init__(self, data: dict, events: list[dict]):
        self.data = data
        self.events = events
        self.cond = threading.Condition()
        self.inbox: list[str] = []          # user messages for a running agent
        self.stop_requested = False
        self.lock = threading.RLock()

    @property
    def id(self) -> str:
        return self.data["id"]

    @property
    def dir(self) -> Path:
        return BOOK / self.id

    def save(self) -> None:
        with self.lock:
            self.data["updated"] = _iso()
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.dir / "case.json.tmp"
            tmp.write_text(json.dumps(self.data, indent=2, default=str))
            tmp.replace(self.dir / "case.json")

    def emit(self, type_: str, **payload) -> dict:
        with self.cond:
            ev = {"seq": len(self.events) + 1, "t": _iso(), "ts": time.time(), "type": type_, **payload}
            self.events.append(ev)
            self.dir.mkdir(parents=True, exist_ok=True)
            with open(self.dir / "events.jsonl", "a") as fh:
                fh.write(json.dumps(ev, default=str) + "\n")
            self.cond.notify_all()
        return ev

    def update_event(self, seq: int, **patch) -> None:
        """Tool calls go running -> ok/error; the patch is a new event so the log stays append-only."""
        self.emit("patch", target=seq, patch=patch)

    def wait_events(self, after: int, timeout: float = 15.0) -> list[dict]:
        with self.cond:
            if len(self.events) <= after:
                self.cond.wait(timeout)
            return self.events[after:]

    def summary(self) -> dict:
        d = self.data
        p = d.get("problem") or {}
        return {"id": d["id"], "title": p.get("title") or d.get("first_message", "")[:80],
                "status": d.get("status"), "lob": p.get("lob"), "journey": p.get("journey"),
                "created": d["created"], "updated": d.get("updated"), "reporter": d.get("reporter"),
                "modules": d.get("modules", {}), "sources": len(d.get("source_map", [])),
                "gaps": len(d.get("gaps", [])), "pinned": d.get("pinned", False)}


class Casebook:
    def __init__(self):
        self.cases: dict[str, Case] = {}
        self.lock = threading.Lock()
        self._load()

    def _load(self) -> None:
        if not BOOK.exists():
            return
        for d in sorted(BOOK.iterdir()):
            f = d / "case.json"
            if not f.exists():
                continue
            try:
                data = json.loads(f.read_text())
            except json.JSONDecodeError:
                continue
            events = []
            ev = d / "events.jsonl"
            if ev.exists():
                for line in ev.read_text().splitlines():
                    try:
                        events.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
            # A case interrupted by a restart is marked so, never left "running" forever.
            for mod in data.get("modules", {}).values():
                if mod.get("status") == "running":
                    mod["status"] = "interrupted"
            if data.get("status") in {"capturing", "discovering"}:
                data["status"] = "interrupted"
            self.cases[data["id"]] = Case(data, events)

    def create(self, message: str, reporter: str = "") -> Case:
        cid = time.strftime("c%y%m%d-") + secrets.token_hex(3)
        data = {"id": cid, "created": _iso(), "updated": _iso(), "status": "capturing", "reporter": reporter,
                "first_message": message, "messages": [{"role": "user", "text": message, "at": _iso()}],
                "problem": None, "modules": {"intake": {"status": "running", "started": _iso()}},
                "plan": [], "source_map": [], "gaps": [], "questions": [], "handoff": None,
                "stats": {"tool_calls": 0, "bytes_billed": 0, "atlas_hits": 0, "llm_calls": 0, "tokens": 0}}
        case = Case(data, [])
        with self.lock:
            self.cases[cid] = case
        case.save()
        return case

    def get(self, cid: str) -> Case | None:
        return self.cases.get(cid)

    def list(self) -> list[dict]:
        return sorted((c.summary() for c in self.cases.values()), key=lambda s: s["updated"] or "", reverse=True)

    def delete(self, cid: str) -> bool:
        """Archive, never destroy: the folder moves to casebook/_archived."""
        case = self.cases.pop(cid, None)
        if not case:
            return False
        dest = BOOK / "_archived" / cid
        dest.parent.mkdir(parents=True, exist_ok=True)
        if case.dir.exists():
            case.dir.rename(dest)
        return True
