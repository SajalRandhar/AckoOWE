"""A scripted OpenAI-compatible gateway standing in for Bifrost in tests.
It plays a realistic discovery session for the KYC example, one tool round per request."""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CARD = {
    "title": "Auto buyers stuck at KYC after payment", "lob": "auto",
    "statement": "Car insurance buyers complete payment but stay at the KYC step; policy is not issued.",
    "journey": "Auto retail purchase: payment → KYC → policy issued", "stuck_step": "KYC verification",
    "symptom": "kyc pending/failed after payment", "impact": {"who": "auto retail buyers", "since": "this week"},
    "said": ["customers paid", "stuck at KYC"], "inferred": ["likely provider timeouts routed to manual review"],
    "hypotheses": ["KYC provider timeouts"],
    "journey_states": [{"state": "payment.captured", "meaning": "payment charged"},
                       {"state": "kyc.verified", "meaning": "KYC passed"},
                       {"state": "policy.issued", "meaning": "policy number assigned"}],
    "search_terms": {"tables": ["kyc_request", "payment_flat"], "columns": ["kyc_status"], "events": ["kyc"], "code": ["KycStatus"]},
    "open_questions": [{"question": "Is this all auto, or only car?", "why": "narrows datasets"}],
    "confidence": 0.8, "reply": "Got it: auto buyers paid but are stuck at KYC. Starting source discovery now."}

SCRIPT = [
    ("set_plan", {"why": "Plan first.", "steps": ["Check Atlas", "Find KYC tables", "Profile status", "Events", "Code", "Map"]}),
    ("atlas_search", {"why": "Reuse earlier work.", "terms": ["kyc", "payment", "policy"]}),
    ("warehouse_find_tables", {"why": "KYC tables by name.", "pattern": "kyc_request"}),
    ("warehouse_describe_table", {"why": "Best silver candidate.", "table": "central_kyc_prod_silver.kyc_request_flat"}),
    ("warehouse_profile_column", {"why": "Real KYC vocabulary.", "table": "central_kyc_prod_silver.kyc_request_flat", "column": "status"}),
    ("warehouse_profile_column", {"why": "Guardrail check: PII column.", "table": "central_kyc_prod_silver.kyc_request_flat", "column": "pan"}),
    ("events_search", {"why": "Frontend KYC events.", "pattern": "kyc"}),
    ("event_volume", {"why": "Is the KYC event dropping?", "event": "sg_auto_buy_prod.autobuy_kyc_status"}),
    ("code_search", {"why": "Meaning of SUCCESS vs PARTIAL_SUCCESS.", "query": "PARTIAL_SUCCESS"}),
    ("code_read", {"why": "Read the callback.", "repo": "kyc-service", "path": "src/kyc/service.py", "start": 1, "end": 30}),
    ("record_source", {"why": "Proven by table + code.", "state": "kyc.verified", "kind": "table",
                       "ref": "central_kyc_prod_silver.kyc_request_flat", "how": "status = 'SUCCESS' (PARTIAL_SUCCESS is not complete), time = updated_on",
                       "key": "reference_id", "confidence": 0.85, "evidence_steps": [4, 5, 10], "tags": ["kyc", "auto"],
                       "description": "Central KYC requests, one row per attempt"}),
    ("record_gap", {"why": "Not investigated in this test.", "state": "policy.issued", "missing": "issuance table not checked"}),
    ("warehouse_table_usage", {"why": "Trust signal.", "tables": ["central_kyc_prod_silver.kyc_request_flat"]}),
    ("finish", {"why": "Done.", "summary": "kyc.verified is proven by kyc_request_flat; policy.issued is a gap."}),
]


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        self._send({"data": [{"id": "anthropic/claude-sonnet-5-5"}, {"id": "anthropic/claude-haiku-5-5"},
                             {"id": "mistral/tiny-1"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        H.seen_headers = dict(self.headers)
        tools = body.get("tools") or []
        names = [t["function"]["name"] for t in tools]
        usage = {"total_tokens": 1200}
        if "capture_problem" in names:
            tc = [{"id": "c0", "type": "function", "function": {"name": "capture_problem", "arguments": json.dumps(CARD)}}]
            return self._send({"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": tc}}], "usage": usage})
        if "record" in names:
            tc = [{"id": "r", "type": "function", "function": {"name": "record", "arguments": '{"state":"policy.issued","confidence":0.9}'}}]
            return self._send({"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": tc}}], "usage": usage})
        if not tools:
            return self._send({"choices": [{"message": {"role": "assistant", "content": "ready"}}], "usage": usage})
        n = sum(1 for m in body["messages"] if m["role"] == "tool")
        name, args = SCRIPT[min(n, len(SCRIPT) - 1)]
        tc = [{"id": f"t{n}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]
        return self._send({"choices": [{"message": {"role": "assistant", "content": f"Step {n + 1}: {args['why']}",
                                                    "tool_calls": tc}}], "usage": usage})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
