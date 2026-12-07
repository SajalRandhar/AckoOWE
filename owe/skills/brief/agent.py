"""Brief skill: plain-words problem → structured problem card (deterministic path; the model path runs in owe.discovery)."""
from __future__ import annotations


def run(ctx):
    from owe.discovery.intake import capture_rules
    card, _ = capture_rules([{"role": "user", "text": ctx.input.get("message", "")}])
    ctx.decide(kind="brief", title=f"Brief: {card['title']}", summary=card["statement"],
               subject=dict(type="case", id=ctx.input.get("case", "adhoc")),
               reasoning=[f"LOB {card['lob']}; states {', '.join(s['state'] for s in card['journey_states'])}."],
               evidence=[], confidence=card["confidence"], outcome="captured")
    return card
