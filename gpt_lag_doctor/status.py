"""Read the public OpenAI status page (Statuspage-compatible v2 JSON API)."""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from . import __version__

SUMMARY_URL = "https://status.openai.com/api/v2/summary.json"

CHATGPT_COMPONENT_HINTS = (
    "conversation",
    "chatgpt",
    "login",
    "voice",
    "search",
    "file upload",
    "image generation",
    "deep research",
    "codex",
    "agent",
)

STATUS_LABELS = {
    "operational": "正常",
    "degraded_performance": "性能下降",
    "partial_outage": "部分中断",
    "major_outage": "严重中断",
    "under_maintenance": "维护中",
}

INDICATOR_LABELS = {
    "none": "全部正常",
    "minor": "轻度异常",
    "major": "较重异常",
    "critical": "严重故障",
    "maintenance": "维护中",
    "unknown": "未知",
}


@dataclass
class StatusReport:
    indicator: str = "unknown"
    description: str = ""
    degraded_components: list[tuple[str, str]] = field(default_factory=list)
    incidents: list[dict] = field(default_factory=list)
    error: str | None = None

    @property
    def chatgpt_related(self) -> list[tuple[str, str]]:
        return [
            (name, state)
            for name, state in self.degraded_components
            if any(hint in name.lower() for hint in CHATGPT_COMPONENT_HINTS)
        ]

    def to_dict(self) -> dict:
        return {
            "indicator": self.indicator,
            "description": self.description,
            "degraded_components": [{"name": n, "status": s} for n, s in self.degraded_components],
            "chatgpt_related": [{"name": n, "status": s} for n, s in self.chatgpt_related],
            "incidents": self.incidents,
            "error": self.error,
        }


def parse_summary(data: dict) -> StatusReport:
    status = data.get("status") or {}
    degraded: list[tuple[str, str]] = []
    for comp in data.get("components") or []:
        state = comp.get("status") or "operational"
        if state != "operational" and not comp.get("group"):
            degraded.append((str(comp.get("name") or "?"), state))

    incidents: list[dict] = []
    for inc in data.get("incidents") or []:
        if inc.get("status") in {"resolved", "postmortem"}:
            continue
        updates = inc.get("incident_updates") or []
        incidents.append({
            "name": inc.get("name") or "",
            "status": inc.get("status") or "",
            "impact": inc.get("impact") or "",
            "created_at": inc.get("created_at") or "",
            "latest_update": (updates[0].get("body") if updates else "") or "",
        })

    return StatusReport(
        indicator=str(status.get("indicator") or "unknown"),
        description=str(status.get("description") or ""),
        degraded_components=degraded,
        incidents=incidents,
    )


def fetch_status(url: str = SUMMARY_URL, timeout: float = 10.0, opener=None) -> StatusReport:
    opener = opener or urllib.request.build_opener()
    request = urllib.request.Request(url, headers={"User-Agent": f"gpt-lag-doctor/{__version__}"})
    try:
        with opener.open(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError, ValueError) as exc:
        return StatusReport(error=f"无法读取状态页：{getattr(exc, 'reason', exc)}")
    return parse_summary(data)
