"""Problem intake: turn "Hey, I'm facing X" into a precise, structured problem card.

The card is what every later module works from, so it separates what the reporter SAID
from what the agent INFERRED, lists the journey states that need proof, and turns the
problem into concrete search terms for source discovery.
"""
from __future__ import annotations

import re

from . import llm

LOBS = ["auto", "health", "life", "travel", "electronics", "embedded", "central", "unknown"]

CAPTURE = {"type": "function", "function": {
    "name": "capture_problem",
    "description": "Capture the reporter's problem as a structured card.",
    "parameters": {"type": "object", "properties": {
        "title": {"type": "string", "description": "<= 10 words, specific, e.g. 'Auto UPI payers not getting policy issued'"},
        "statement": {"type": "string", "description": "2-4 sentences: who is affected, where in the journey, what "
                      "happens vs what should happen. Precise, neutral, no speculation."},
        "lob": {"type": "string", "enum": LOBS},
        "journey": {"type": "string", "description": "e.g. 'Auto retail purchase: quote → payment → KYC → policy issued → documents'"},
        "stuck_step": {"type": "string"},
        "symptom": {"type": "string"},
        "expected_outcome": {"type": "string"},
        "impact": {"type": "object", "properties": {"who": {"type": "string"}, "how_many": {"type": "string"},
                   "since": {"type": "string"}, "money_or_risk": {"type": "string"}}},
        "said": {"type": "array", "items": {"type": "string"}, "description": "facts the reporter stated"},
        "inferred": {"type": "array", "items": {"type": "string"}, "description": "your inferences, labeled as such"},
        "hypotheses": {"type": "array", "items": {"type": "string"}},
        "journey_states": {"type": "array", "description": "ordered states that need a production proof source",
                           "items": {"type": "object", "properties": {
                               "state": {"type": "string", "description": "dotted id, e.g. payment.captured"},
                               "meaning": {"type": "string"}, "evidence_hint": {"type": "string"}},
                               "required": ["state", "meaning"]}},
        "search_terms": {"type": "object", "properties": {
            "tables": {"type": "array", "items": {"type": "string"}},
            "columns": {"type": "array", "items": {"type": "string"}},
            "events": {"type": "array", "items": {"type": "string"}},
            "code": {"type": "array", "items": {"type": "string"}}}},
        "open_questions": {"type": "array", "items": {"type": "object", "properties": {
            "question": {"type": "string"}, "why": {"type": "string"}}, "required": ["question"]},
            "description": "at most 3, only ones that change where we look"},
        "confidence": {"type": "number", "description": "0-1, how well the problem is understood"},
        "reply": {"type": "string", "description": "short, warm message to the reporter: your understanding in one "
                  "line, that discovery is starting now, and the open questions if any"},
    }, "required": ["title", "statement", "lob", "journey", "journey_states", "search_terms", "reply", "confidence"]}}}

SYSTEM = """You are OWE's Problem Intake agent at ACKO (Indian digital insurer: auto, health, life, travel,
electronics; central services: payments, KYC, communications, user accounts).
People report problems in plain words ("customers paid but didn't get the policy"). Your job is to
capture the problem precisely so Source Discovery can find the production data that proves where
customers are in their journey. Be specific about the journey and its states. Keep what was SAID
separate from what you INFER. Prefer ACKO vocabulary: proposal, quote, policy issuance, KYC, NCB, IDV,
inspection, endorsement, claim, FNOL, Juspay/Razorpay, UPI, mandate. Search terms must be short
snake_case fragments that would appear in table, column, event or code names (e.g. kyc_status,
policy_issued, payment_flat, tap_btn_checkout). Ask at most 3 questions, only if they change where to look.
Never ask for customer personal data. Always call capture_problem."""


def capture(messages: list[dict], model: str | None = None) -> tuple[dict, dict]:
    """messages: [{"role": "user"|"assistant", "text"}]. Returns (card, llm_meta)."""
    chat = [{"role": "system", "content": SYSTEM}]
    for m in messages:
        chat.append({"role": m["role"], "content": m["text"]})
    r = llm.chat(chat, tools=[CAPTURE], tool_choice={"type": "function", "function": {"name": "capture_problem"}},
                 max_tokens=2500, model=model)
    call = next((c for c in r["tool_calls"] if c["name"] == "capture_problem"), None)
    if not call:
        raise llm.LLMError("model did not return a problem card")
    card = normalize(call["arguments"])
    return card, {"ms": r["ms"], "usage": r["usage"], "mode": "llm"}


def normalize(card: dict) -> dict:
    card = dict(card)
    card["lob"] = card.get("lob") if card.get("lob") in LOBS else "unknown"
    st = card.get("search_terms") or {}
    card["search_terms"] = {k: [re.sub(r"[^a-z0-9_]", "_", t.lower()).strip("_") for t in st.get(k, []) if t][:8]
                            for k in ("tables", "columns", "events", "code")}
    card["journey_states"] = [s for s in card.get("journey_states", []) if s.get("state")][:12]
    card["open_questions"] = card.get("open_questions", [])[:3]
    card.setdefault("said", [])
    card.setdefault("inferred", [])
    card.setdefault("hypotheses", [])
    card["confidence"] = max(0.0, min(1.0, float(card.get("confidence") or 0.5)))
    return card


# -- rule-based fallback (no LLM reachable) -----------------------------------------------
LOB_WORDS = {
    "auto": r"\b(car|bike|two.?wheeler|motor|vehicle|auto|idv|ncb|inspection|rto)\b",
    "health": r"\b(health|hospital|cashless|medical|opd|gmc|mediclaim)\b",
    "life": r"\b(life|term plan|term insurance)\b",
    "travel": r"\b(travel|trip|visa|flight)\b",
    "electronics": r"\b(phone|laptop|electronics|device|screen)\b",
}
STAGE_WORDS = [
    (r"pa(y|id|yment)|upi|card|juspay|razorpay|refund|mandate", "payment",
     ["payment.initiated", "payment.captured"], ["payment", "refund", "mandate"]),
    (r"kyc|ckyc|aadhaar|pan", "kyc", ["kyc.started", "kyc.verified"], ["kyc"]),
    (r"polic(y|ies)|issu", "policy", ["policy.issued"], ["policy", "issuance"]),
    (r"document|pdf|email|whatsapp|sms|communicat", "communication", ["document.sent", "document.delivered"],
     ["communication", "document"]),
    (r"claim|fnol|garage|surveyor", "claim", ["claim.registered", "claim.documents_requested", "claim.under_review",
                                              "claim.approved", "claim.settled"], ["claim", "claim_stage"]),
    (r"inspection", "inspection", ["inspection.scheduled", "inspection.completed"], ["inspection"]),
    (r"quote|checkout|plan", "purchase", ["quote.created", "checkout.started"], ["quote", "checkout", "proposal"]),
]


def capture_rules(messages: list[dict]) -> tuple[dict, dict]:
    text = " ".join(m["text"] for m in messages if m["role"] == "user")
    low = text.lower()
    lob = next((k for k, rx in LOB_WORDS.items() if re.search(rx, low)), "unknown")
    states, terms = [], []
    for rx, _, sts, ts in STAGE_WORDS:
        if re.search(rx, low):
            states += sts
            terms += ts
    if not states:
        states, terms = ["journey.started", "journey.completed"], [w for w in re.findall(r"[a-z]{5,}", low)][:4]
    title = text.strip().split(".")[0][:70]
    card = normalize({
        "title": title, "statement": text.strip()[:600], "lob": lob,
        "journey": f"{lob} journey: " + " → ".join(states), "stuck_step": "", "symptom": text.strip()[:200],
        "said": [text.strip()[:300]], "inferred": ["Captured with keyword rules because the LLM was unreachable."],
        "journey_states": [{"state": s, "meaning": s.replace(".", " ")} for s in states],
        "search_terms": {"tables": terms, "columns": [f"{t}_status" for t in terms[:3]], "events": terms, "code": terms},
        "open_questions": [{"question": "Since when is this happening, and roughly how many customers?",
                            "why": "bounds the time window to check"}],
        "confidence": 0.35,
        "reply": "I've captured this with simple keyword rules (the AI gateway isn't reachable), and source "
                 "discovery is starting now.",
    })
    return card, {"mode": "rules"}


# -- Voice of Customer seed ---------------------------------------------------------------
VOC_LOB = {"auto": "auto", "health": "health", "hcrm": "health", "gmc": "health", "life": "life", "travel": "travel",
           "airpass": "travel", "electronic": "electronics", "embedded": "embedded"}


def apply_voc(card: dict, voc: dict, mode: str) -> dict:
    """A case started from a VoC pain point already knows its LoB, journey and scale: use them.

    The model (or keyword rules) may still add states and hypotheses; facts from the ticket data win.
    """
    if not voc:
        return card
    card = dict(card)
    low = (voc.get("lob") or "").lower()
    lob = next((v for k, v in VOC_LOB.items() if k in low), card.get("lob") or "unknown")
    journey, typ, reason = voc.get("journey") or "", voc.get("type") or "", voc.get("reason") or ""
    card["lob"] = lob
    card["title"] = f"{reason} · {journey}"[:80]
    card["stuck_step"] = card.get("stuck_step") or f"{typ}: {reason}"
    imp = dict(card.get("impact") or {})
    imp.setdefault("who", f"{voc.get('lob')} customers in {journey}")
    imp["how_many"] = f"{int(voc.get('tickets') or 0):,} support tickets"
    imp.setdefault("since", f"VoC board {voc.get('day') or ''}".strip())
    card["impact"] = imp
    focus = f"{journey} {typ} {reason}".lower()
    if mode == "rules":
        states, terms = [], []
        for rx, _, sts, ts in STAGE_WORDS:
            if re.search(rx, focus):
                states += sts
                terms += ts
        if states:
            card["journey_states"] = [{"state": x, "meaning": x.replace(".", " ")} for x in states]
            card["search_terms"] = {"tables": terms, "columns": [f"{t}_status" for t in terms[:3]], "events": terms, "code": terms}
        card["open_questions"] = []
        card["confidence"] = max(card.get("confidence") or 0, 0.55)
    card["journey"] = f"{journey} ({lob}): " + " → ".join(x["state"] for x in card.get("journey_states", []))
    card["said"] = [f"#{voc.get('rank')} customer pain point: {typ} — {reason} ({int(voc.get('tickets') or 0):,} tickets)"] + \
        [x for x in card.get("said", []) if len(x) < 400][:3]
    card.setdefault("inferred", []).insert(0, "LoB, journey and volume come from support-ticket data (Voice of Customer).")
    return normalize(card)
