"""Transport layer: one small client per API shape, standard library only.

Every call returns a Reply, never raises for a provider error, so the router can
fall through to the next model in the chain.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from .registry import Model, Provider, provider as get_provider

USER_AGENT = "ai-crew/0.1 (+https://github.com/alambrator100k)"


@dataclass
class Reply:
    ok: bool
    text: str = ""
    error: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    raw: dict = field(default_factory=dict)


class _Limiter:
    """Simple minimum-interval limiter per provider, kept in memory."""

    def __init__(self) -> None:
        self._last: dict[str, float] = {}

    def wait(self, name: str, rpm: int) -> None:
        if rpm <= 0:
            return
        gap = 60.0 / rpm
        now = time.time()
        last = self._last.get(name, 0.0)
        delay = gap - (now - last)
        if delay > 0:
            time.sleep(min(delay, 5.0))
        self._last[name] = time.time()


_limiter = _Limiter()


def _post(url: str, payload: dict, headers: dict, timeout: int = 120) -> tuple[int, dict | str]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", USER_AGENT)
    for key, value in headers.items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        return exc.code, detail
    except Exception as exc:  # network, DNS, timeout
        return 0, f"{type(exc).__name__}: {exc}"


def _messages(prompt: str, system: str | None, image_url: str | None) -> list[dict]:
    msgs: list[dict] = []
    if system:
        msgs.append({"role": "system", "content": system})
    if image_url:
        msgs.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": image_url}},
                ],
            }
        )
    else:
        msgs.append({"role": "user", "content": prompt})
    return msgs


def call(
    model: Model,
    prompt: str,
    system: str | None = None,
    image_url: str | None = None,
    max_tokens: int = 1024,
    temperature: float = 0.3,
    retries: int = 2,
) -> Reply:
    prov = get_provider(model.provider)
    if prov is None:
        return Reply(ok=False, error=f"unknown provider {model.provider}")
    key = prov.key()
    if key is None:
        return Reply(ok=False, error=f"missing key: set {prov.env}")

    _limiter.wait(prov.name, prov.rpm)

    last = Reply(ok=False, error="not attempted")
    for attempt in range(retries + 1):
        started = time.time()
        if prov.kind == "openai":
            last = _openai_chat(prov, key, model, prompt, system, image_url, max_tokens, temperature)
        elif prov.kind == "cohere":
            last = _cohere_chat(prov, key, model, prompt, system, max_tokens, temperature)
        elif prov.kind == "gemini":
            last = _gemini_chat(prov, key, model, prompt, system, max_tokens, temperature)
        else:
            last = Reply(ok=False, error=f"provider kind {prov.kind} not wired yet")
        last.latency_ms = int((time.time() - started) * 1000)
        if last.ok:
            return last
        if _retryable(last.error) and attempt < retries:
            time.sleep(1.5 * (attempt + 1))
            continue
        return last
    return last


def _retryable(error: str) -> bool:
    return any(token in error for token in ("429", "500", "502", "503", "504", "timed out", "URLError"))


def _openai_chat(prov: Provider, key: str, model: Model, prompt: str, system, image_url, max_tokens, temperature) -> Reply:
    payload = {
        "model": model.id,
        "messages": _messages(prompt, system, image_url),
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    headers = {"Authorization": f"Bearer {key}"}
    if prov.name == "openrouter":
        headers["HTTP-Referer"] = "https://github.com/alambrator100k"
        headers["X-Title"] = "AI Crew"
    status, data = _post(f"{prov.base_url}/chat/completions", payload, headers)
    if status != 200 or not isinstance(data, dict):
        return Reply(ok=False, error=f"HTTP {status}: {str(data)[:300]}")
    try:
        choice = data["choices"][0]["message"]
        text = choice.get("content") or ""
        if isinstance(text, list):
            text = "".join(part.get("text", "") for part in text if isinstance(part, dict))
        usage = data.get("usage") or {}
        return Reply(
            ok=True,
            text=text.strip(),
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            raw=data,
        )
    except Exception as exc:
        return Reply(ok=False, error=f"bad response shape: {exc}")


def _cohere_chat(prov: Provider, key: str, model: Model, prompt: str, system, max_tokens, temperature) -> Reply:
    payload = {
        "model": model.id,
        "messages": _messages(prompt, system, None),
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    status, data = _post(f"{prov.base_url}/v2/chat", payload, {"Authorization": f"Bearer {key}"})
    if status != 200 or not isinstance(data, dict):
        return Reply(ok=False, error=f"HTTP {status}: {str(data)[:300]}")
    try:
        parts = data["message"]["content"]
        text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
        usage = (data.get("usage") or {}).get("tokens") or {}
        return Reply(
            ok=True,
            text=text.strip(),
            prompt_tokens=int(usage.get("input_tokens") or 0),
            completion_tokens=int(usage.get("output_tokens") or 0),
            raw=data,
        )
    except Exception as exc:
        return Reply(ok=False, error=f"bad response shape: {exc}")


def ping(model: Model) -> Reply:
    """One tiny call: does this employee actually answer right now?"""
    return call(model, "Reply with the single word: ready", max_tokens=8, temperature=0, retries=0)


def _gemini_chat(prov: Provider, key: str, model: Model, prompt: str, system, max_tokens, temperature) -> Reply:
    """Gemini's native endpoint. Authorization keys (AQ.*) go in a header, not the URL."""
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature},
    }
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    status, data = _post(
        f"{prov.base_url}/models/{model.id}:generateContent", payload, {"x-goog-api-key": key}
    )
    if status != 200 or not isinstance(data, dict):
        return Reply(ok=False, error=f"HTTP {status}: {str(data)[:300]}")
    try:
        candidate = (data.get("candidates") or [{}])[0]
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
        usage = data.get("usageMetadata") or {}
        return Reply(
            ok=True,
            text=text.strip(),
            prompt_tokens=int(usage.get("promptTokenCount") or 0),
            completion_tokens=int(usage.get("candidatesTokenCount") or 0),
            raw=data,
        )
    except Exception as exc:
        return Reply(ok=False, error=f"bad response shape: {exc}")