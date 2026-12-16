"""Measure connection quality to OpenAI endpoints through the current system/env proxy.

Only timing is recorded. HTTP error codes (401/403) still count as "reachable" because
the goal is to measure round-trip latency of the current network path.
"""

from __future__ import annotations

import math
import socket
import statistics
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from . import __version__

DEFAULT_TARGETS = (
    ("chatgpt", "ChatGPT 网页入口", "https://chatgpt.com/"),
    ("api", "OpenAI API", "https://api.openai.com/v1/models"),
    ("status", "OpenAI 状态页", "https://status.openai.com/api/v2/status.json"),
)
USER_AGENT = f"gpt-lag-doctor/{__version__}"


@dataclass
class ProbeResult:
    key: str
    name: str
    url: str
    samples_ms: list[float] = field(default_factory=list)
    statuses: list[int] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def attempts(self) -> int:
        return len(self.samples_ms) + len(self.errors)

    @property
    def failure_rate(self) -> float:
        return len(self.errors) / self.attempts if self.attempts else 1.0

    @property
    def median_ms(self) -> float | None:
        return statistics.median(self.samples_ms) if self.samples_ms else None

    @property
    def p90_ms(self) -> float | None:
        if not self.samples_ms:
            return None
        ordered = sorted(self.samples_ms)
        idx = max(0, math.ceil(0.9 * len(ordered)) - 1)
        return ordered[idx]

    @property
    def min_ms(self) -> float | None:
        return min(self.samples_ms) if self.samples_ms else None

    @property
    def jitter_ms(self) -> float | None:
        if self.p90_ms is None or self.median_ms is None:
            return None
        return self.p90_ms - self.median_ms

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "name": self.name,
            "url": self.url,
            "attempts": self.attempts,
            "failures": len(self.errors),
            "failure_rate": round(self.failure_rate, 3),
            "median_ms": _round(self.median_ms),
            "p90_ms": _round(self.p90_ms),
            "min_ms": _round(self.min_ms),
            "jitter_ms": _round(self.jitter_ms),
            "statuses": self.statuses,
            "errors": self.errors[:3],
        }


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


def measure_once(url: str, timeout: float, opener=None) -> tuple[float | None, int | None, str | None]:
    """Return (elapsed_ms_to_first_byte, http_status, error)."""
    opener = opener or urllib.request.build_opener()
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    start = time.perf_counter()
    try:
        response = opener.open(request, timeout=timeout)
        try:
            response.read(1)
            status = getattr(response, "status", None) or response.getcode()
        finally:
            response.close()
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.close()
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return None, None, str(reason)
    return (time.perf_counter() - start) * 1000.0, status, None


def run_net_check(
    targets=DEFAULT_TARGETS,
    samples: int = 5,
    timeout: float = 10.0,
    pause: float = 0.3,
    measure=measure_once,
    sleep=time.sleep,
) -> list[ProbeResult]:
    opener = urllib.request.build_opener()
    results: list[ProbeResult] = []
    for key, name, url in targets:
        result = ProbeResult(key=key, name=name, url=url)
        for i in range(samples):
            elapsed, status, error = measure(url, timeout, opener)
            if error is not None or elapsed is None:
                result.errors.append(error or "unknown error")
            else:
                result.samples_ms.append(elapsed)
                if status is not None:
                    result.statuses.append(int(status))
            if i < samples - 1 and pause > 0:
                sleep(pause)
        results.append(result)
    return results


def describe_proxies(getter=urllib.request.getproxies) -> dict[str, str]:
    """Return proxies in use with any embedded credentials stripped."""
    described: dict[str, str] = {}
    for scheme, raw in (getter() or {}).items():
        if scheme == "no" or not raw:
            continue
        parts = urlsplit(raw if "://" in raw else f"http://{raw}")
        host = parts.hostname or raw
        port = f":{parts.port}" if parts.port else ""
        described[scheme] = f"{parts.scheme}://{host}{port}"
    return described
