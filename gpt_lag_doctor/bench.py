"""Optional: benchmark streaming speed of models through the official API.

Requires your own API key in the OPENAI_API_KEY environment variable. API speed is
not identical to ChatGPT web speed, but it shows whether a model itself is slow right
now and helps compare models before switching in the web UI.
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from . import __version__
from .tokens import estimate_tokens

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_PROMPT = "用大约 300 字介绍水循环的过程，分成三段。"


@dataclass
class BenchResult:
    model: str
    ttft_ms: float | None = None
    total_ms: float | None = None
    completion_tokens: int | None = None
    tokens_estimated: bool = False
    chars: int = 0
    error: str | None = None

    @property
    def tokens_per_sec(self) -> float | None:
        if not self.completion_tokens or self.ttft_ms is None or self.total_ms is None:
            return None
        gen_seconds = (self.total_ms - self.ttft_ms) / 1000.0
        if gen_seconds <= 0:
            return None
        return self.completion_tokens / gen_seconds

    def to_dict(self) -> dict:
        tps = self.tokens_per_sec
        return {
            "model": self.model,
            "ttft_ms": None if self.ttft_ms is None else round(self.ttft_ms, 1),
            "total_ms": None if self.total_ms is None else round(self.total_ms, 1),
            "completion_tokens": self.completion_tokens,
            "tokens_estimated": self.tokens_estimated,
            "tokens_per_sec": None if tps is None else round(tps, 1),
            "chars": self.chars,
            "error": self.error,
        }


def iter_sse_events(lines):
    """Yield decoded JSON payloads from an iterable of SSE lines (bytes or str)."""
    for raw in lines:
        line = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        try:
            yield json.loads(payload)
        except ValueError:
            continue


def consume_stream(lines, start: float, clock=time.perf_counter) -> tuple[float | None, int, int | None, str]:
    """Return (ttft_ms, chars, completion_tokens, text) from a streaming response."""
    ttft_ms = None
    chars = 0
    completion_tokens = None
    pieces: list[str] = []
    for event in iter_sse_events(lines):
        usage = event.get("usage")
        if isinstance(usage, dict) and usage.get("completion_tokens") is not None:
            completion_tokens = int(usage["completion_tokens"])
        for choice in event.get("choices") or []:
            delta = (choice or {}).get("delta") or {}
            content = delta.get("content")
            if content:
                if ttft_ms is None:
                    ttft_ms = (clock() - start) * 1000.0
                chars += len(content)
                pieces.append(content)
    return ttft_ms, chars, completion_tokens, "".join(pieces)


def _post_stream(url: str, api_key: str, body: dict, timeout: float, opener):
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "User-Agent": f"gpt-lag-doctor/{__version__}",
        },
        method="POST",
    )
    return opener.open(request, timeout=timeout)


def run_bench(
    model: str,
    api_key: str,
    base_url: str = DEFAULT_BASE_URL,
    prompt: str = DEFAULT_PROMPT,
    max_tokens: int = 400,
    timeout: float = 60.0,
    opener=None,
    clock=time.perf_counter,
) -> BenchResult:
    opener = opener or urllib.request.build_opener()
    url = base_url.rstrip("/") + "/chat/completions"
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_completion_tokens": max_tokens,
    }
    result = BenchResult(model=model)
    for attempt in range(2):
        start = clock()
        try:
            response = _post_stream(url, api_key, body, timeout, opener)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            exc.close()
            if attempt == 0 and exc.code == 400 and "max_completion_tokens" in detail:
                body.pop("max_completion_tokens", None)
                body["max_tokens"] = max_tokens
                continue
            result.error = f"HTTP {exc.code}: {detail}"
            return result
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as exc:
            result.error = str(getattr(exc, "reason", exc))
            return result

        try:
            ttft_ms, chars, completion_tokens, text = consume_stream(response, start, clock)
        except (socket.timeout, TimeoutError, OSError) as exc:
            result.error = f"读取流式响应失败：{exc}"
            return result
        finally:
            response.close()

        result.total_ms = (clock() - start) * 1000.0
        result.ttft_ms = ttft_ms
        result.chars = chars
        if completion_tokens is None and text:
            result.completion_tokens = estimate_tokens(text)
            result.tokens_estimated = True
        else:
            result.completion_tokens = completion_tokens
        if ttft_ms is None:
            result.error = "响应里没有收到任何文本内容"
        return result
    return result
