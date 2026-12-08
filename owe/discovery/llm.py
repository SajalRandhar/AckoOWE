"""Model access for Brief and Source Discovery through ACKO's Bifrost gateway.

Same contract as `integrations/bifrost.py`: OpenAI-compatible, `Authorization: Bearer sk-bf-…`,
`{base}/models` and `{base}/chat/completions`, verified TLS. Adds tool calling, a Provider + Model
selection that is validated server-side and pinned on each case, and live model qualification.
"""
from __future__ import annotations

import json
import hashlib
import hmac
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import DATA_DIR, PREFS_FILE, bifrost_email, bifrost_key, settings

KEY_PATTERN = re.compile(r"sk-bf-[A-Za-z0-9_-]{8,250}")


class LLMError(Exception):
    pass


def _tls() -> ssl.SSLContext:
    """Verified TLS for the ACKO gateway.

    ACKO's gateway uses a corporate root that the operating system trusts but Python's bundled certifi list
    does not, which fails with CERTIFICATE_VERIFY_FAILED. So we trust certifi AND the system bundle
    (macOS: /etc/ssl/cert.pem, the same file the OpenCode setup uses). `OWE_BIFROST_CA_FILE` can add a PEM
    file for other machines. Verification stays on in every case.
    """
    ctx = ssl.create_default_context()
    try:
        from certifi import where
        ctx.load_verify_locations(cafile=where())
    except ImportError:
        pass
    system_bundle = "/etc/ssl/cert.pem" if sys.platform == "darwin" else None
    for extra in (system_bundle, os.environ.get("OWE_BIFROST_CA_FILE", "").strip() or None):
        if extra and os.path.isfile(extra):
            ctx.load_verify_locations(cafile=extra)
    return ctx


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _request(path: str, body: dict | None = None, timeout: int | None = None, key: str | None = None) -> dict:
    key = key or bifrost_key()
    if not key:
        raise LLMError("No Bifrost key yet. Add it under Status → Connections, or set OWE_BIFROST_API_KEY in .env.")
    # One generic gateway link, as in the Ackathon setup file: models at {root}/v1/models, chat at {root}/openai/...
    root = settings.bifrost_url.removesuffix("/openai")
    url = f"{root}/v1/models" if path == "models" else f"{root}/openai/{path}"
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json", "Content-Type": "application/json"}
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=headers)
    local = any(h in url for h in ("://127.0.0.1", "://localhost"))
    handlers = [_NoRedirect(), urllib.request.HTTPSHandler(context=_tls())]
    if local:
        handlers.append(urllib.request.ProxyHandler({}))
    try:
        with urllib.request.build_opener(*handlers).open(req, timeout=timeout or settings.bifrost_timeout) as resp:
            return json.loads(resp.read(8 * 1024 * 1024))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:400]
        if exc.code in (401, 403):
            raise LLMError(f"Bifrost did not accept the key ({exc.code}).") from None
        raise LLMError(f"Bifrost {exc.code} on {path}: {detail}") from None
    except ssl.SSLError as exc:
        raise LLMError(f"TLS error reaching Bifrost ({exc}). On macOS run 'Install Certificates.command' for your "
                       "Python, or `pip install certifi`.") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise LLMError(f"Bifrost not reachable at {settings.bifrost_url} ({getattr(exc, 'reason', exc)}). "
                       "Are you on the ACKO network/VPN?") from None


def chat(messages: list[dict], tools: list[dict] | None = None, tool_choice=None, max_tokens: int = 4096,
         temperature: float = 0.2, model: str | None = None) -> dict:
    """Returns {"content", "tool_calls": [{id, name, arguments}], "usage", "ms", "finish_reason"}."""
    model = model or default_model()
    if not model:
        raise LLMError("No model selected. Choose a provider and model in the composer.")
    body = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature}
    if bifrost_email():
        body["user"] = bifrost_email()
    if tools:
        body["tools"] = tools
        body["tool_choice"] = tool_choice or "auto"
    t0, last = time.time(), None
    for attempt in range(3):
        try:
            res = _request("chat/completions", body)
            break
        except LLMError as exc:
            last = exc
            msg = str(exc)
            if "did not accept" in msg or "No Bifrost key" in msg or (" 4" in msg[:14] and "429" not in msg):
                raise
            time.sleep(2 * (attempt + 1))
    else:
        raise last  # type: ignore[misc]
    choice = (res.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    calls = []
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function", {})
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {"_raw": fn.get("arguments")}
        calls.append({"id": tc.get("id") or f"call_{len(calls)}", "name": fn.get("name"), "arguments": args})
    content = msg.get("content")
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return {"content": content or "", "tool_calls": calls, "usage": res.get("usage") or {},
            "ms": int((time.time() - t0) * 1000), "finish_reason": choice.get("finish_reason")}


# -- Provider + Model selection (repo rule: shared selector, validated server-side, pinned per agent run) --------------
QUALIFIED_FAMILIES = [
    (r"claude-(fable|mythos|opus|sonnet)-[5-9]", "Anthropic frontier: best for multi-step discovery"),
    (r"claude-(opus|sonnet)-4", "Anthropic: strong tool use"),
    (r"claude-haiku-[4-9]", "Anthropic fast tier: fine for Brief, lighter discovery"),
    (r"(^|/)(gpt-5|gpt-4\.1|o3|o4)", "OpenAI: tool calling"),
    (r"gemini-(2\.5|[3-9])-(pro|flash)", "Google: tool calling"),
]
_CHECKS = DATA_DIR / "model_checks.json"
_cache: dict = {"at": 0, "ids": [], "error": None, "identity": None}


def _json(path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _opencode_models(key: str) -> set[str]:
    """Use the local OpenCode catalog only for the same gateway and virtual key.

    These entries are configured by the user, not confirmed by the gateway.
    Never import OpenCode's credentials into OWE or send them to another URL.
    """
    if not key:
        return set()
    config_dir = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode"
    models = set()
    for name in ("opencode.json", "opencode.jsonc"):
        try:
            text = (config_dir / name).read_text()
            # JSONC comments and trailing commas, without modifying quoted strings.
            text = re.sub(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/',
                          lambda m: m.group() if m.group().startswith('"') else '', text)
            text = re.sub(r'"(?:\\.|[^"\\])*"|,\s*(?=[}\]])',
                          lambda m: m.group() if m.group().startswith('"') else '', text)
            config = json.loads(text)
            provider = (config.get("providers") or config.get("provider") or {}).get("bifrost", {})
            options = provider.get("settings") or provider.get("options") or {}
            configured_key = options.get("apiKey", "")
            if isinstance(configured_key, str) and re.fullmatch(r"\{env:[A-Za-z_][A-Za-z0-9_]*\}", configured_key):
                configured_key = os.environ.get(configured_key[5:-1], "")
            base = options.get("baseURL", "")
            if (not isinstance(configured_key, str) or not hmac.compare_digest(configured_key, key)
                    or not isinstance(base, str)
                    or base.rstrip("/").removesuffix("/openai") != settings.bifrost_url.rstrip("/").removesuffix("/openai")):
                continue
            for mid, spec in (provider.get("models") or {}).items():
                if not isinstance(mid, str) or not isinstance(spec, dict) or spec.get("disabled"):
                    continue
                actual = spec.get("modelID", mid)
                if isinstance(actual, str) and actual.strip():
                    models.add(actual)
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return models


def available_models(force: bool = False) -> tuple[list[str], str | None]:
    key = bifrost_key()
    identity = (hashlib.sha256(key.encode()).digest(), settings.bifrost_url)
    if force or identity != _cache.get("identity") or time.time() - _cache["at"] >= 300:
        try:
            res = _request("models", timeout=10, key=key)
            ids = sorted({m.get("id") for m in res.get("data", []) if isinstance(m.get("id"), str)})
            _cache.update(at=time.time(), ids=ids, error=None, identity=identity)
        except LLMError as exc:
            _cache.update(at=time.time(), ids=[], error=str(exc), identity=identity)
    if _cache["error"]:
        return [], _cache["error"]
    ids = sorted(set(_cache["ids"]) | _opencode_models(key))
    return ids, None if ids else "Bifrost returned no models for this key."


def qualification(mid: str) -> tuple[bool, str, str | None]:
    chk = _json(_CHECKS, {}).get(mid)
    reason = next((why for pat, why in QUALIFIED_FAMILIES if re.search(pat, mid, re.I)), None)
    if chk:
        return bool(chk["ok"]), chk["note"], chk.get("at")
    return bool(reason), reason or "not verified for tool use", None


def default_model() -> str:
    if settings.model:
        return settings.model
    pref = _json(PREFS_FILE, {}).get("model")
    ids, _ = available_models()
    if pref and (pref in ids or not ids):
        return pref
    def rank(m):
        i = next((k for k, (pat, _) in enumerate(QUALIFIED_FAMILIES) if re.search(pat, m, re.I)), 99)
        return (not qualification(m)[0], i, m)
    return sorted(ids, key=rank)[0] if ids else ""


def set_default(provider: str, model: str) -> dict:
    sel = validate_selection(provider, model)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PREFS_FILE.write_text(json.dumps({"provider": sel["provider"], "model": sel["model"]}))
    return sel


def validate_selection(provider: str, model: str) -> dict:
    """Server-side check of the Provider + Model pair before an agent run is created (AGENTS.md)."""
    if provider != settings.provider:
        raise ValueError("Choose a connected model provider.")
    ids, err = available_models()
    if ids and model not in ids:
        raise ValueError("Choose a model available to your key.")
    if not ids and not model:
        raise ValueError(err or "No models available.")
    return {"provider": provider, "model": model}


def catalog() -> dict:
    ids, err = available_models()
    d = default_model()
    models = []
    for mid in (ids or ([d] if d else [])):
        ok, why, checked = qualification(mid)
        configured_only = mid not in _cache["ids"] and mid in ids
        if configured_only and not checked:
            ok, why = False, "Configured in OpenCode; not listed by Bifrost or verified for tool use"
        models.append({"id": mid, "qualified": ok, "why": why, "checked": checked, "default": mid == d,
                       "configured_only": configured_only})
    models.sort(key=lambda m: (not m["default"], not m["qualified"], m["id"]))
    return {"providers": [{"id": "bifrost", "name": "Bifrost (ACKO gateway)", "connected": bool(ids),
                           "url": settings.bifrost_url}],
            "provider": "bifrost", "models": models, "default": d, "error": err, "key_set": bool(bifrost_key())}


EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def connect(key: str, email: str) -> dict:
    """Connections: the Bifrost key and the email that goes with it. Both are required."""
    from .config import save_bifrost
    key = (key or "").strip()
    email = (email or "").strip()
    if not KEY_PATTERN.fullmatch(key):
        raise ValueError("Enter a valid Bifrost key (it starts with sk-bf-).")
    if not EMAIL_PATTERN.fullmatch(email):
        raise ValueError("Enter the email that goes with your Bifrost key.")
    res = _request("models", timeout=15, key=key)
    if not res.get("data") and not _opencode_models(key):
        raise ValueError("Bifrost returned no models for this key.")
    save_bifrost(key, email)
    _cache.update(at=0)
    return catalog()


def check_model(model: str) -> dict:
    """Live qualification: the model must make a valid tool call through Bifrost."""
    tool = {"type": "function", "function": {"name": "record", "description": "Record a value", "parameters": {
        "type": "object", "properties": {"state": {"type": "string"}, "confidence": {"type": "number"}},
        "required": ["state", "confidence"]}}}
    t0 = time.time()
    try:
        r = chat([{"role": "user", "content": "Call the record tool with state='policy.issued' and confidence 0.9."}],
                 tools=[tool], max_tokens=200, model=model)
        call = (r["tool_calls"] or [{}])[0]
        ok = call.get("name") == "record" and call.get("arguments", {}).get("state") == "policy.issued"
        note = "passed a live tool-call check" if ok else "did not produce a valid tool call"
    except LLMError as exc:
        ok, note = False, f"check failed: {str(exc)[:160]}"
    res = {"ok": ok, "note": note, "ms": int((time.time() - t0) * 1000),
           "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    checks = _json(_CHECKS, {})
    checks[model] = res
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _CHECKS.write_text(json.dumps(checks, indent=2))
    return res


def health() -> dict:
    ids, err = available_models()
    return {"ok": bool(ids), "url": settings.bifrost_url, "provider": "bifrost", "model": default_model(),
            "key_set": bool(bifrost_key()), "email": bifrost_email(), "models": len(ids), "error": err}
