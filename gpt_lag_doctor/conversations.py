"""Parse ChatGPT data exports (conversations.json) or copied chat text and size them up."""

from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .tokens import estimate_tokens

HEAVY_TOKENS = 30_000
VERY_HEAVY_TOKENS = 100_000
HEAVY_MESSAGES = 80
VERY_HEAVY_MESSAGES = 200

LEVEL_LABELS = {"ok": "正常", "heavy": "偏重", "very_heavy": "过重"}

# Speaker markers that appear when copying a conversation out of the ChatGPT web UI.
PLAIN_TEXT_MARKERS = re.compile(
    r"^(?:You said:|ChatGPT said:|您说：|你说：|ChatGPT 说：|ChatGPT说：)\s*$",
    re.MULTILINE,
)


@dataclass
class Message:
    role: str
    text: str
    create_time: float | None = None


@dataclass
class Conversation:
    title: str
    messages: list[Message] = field(default_factory=list)
    conversation_id: str = ""
    update_time: float | None = None
    model: str = ""
    message_count_override: int | None = None

    @property
    def message_count(self) -> int:
        if self.message_count_override is not None:
            return self.message_count_override
        return sum(1 for m in self.messages if m.role in {"user", "assistant"})

    @property
    def char_count(self) -> int:
        return sum(len(m.text) for m in self.messages)

    @property
    def est_tokens(self) -> int:
        return sum(estimate_tokens(m.text) for m in self.messages)

    @property
    def level(self) -> str:
        return assess_level(self.est_tokens, self.message_count)


def assess_level(est_tokens: int, message_count: int) -> str:
    if est_tokens >= VERY_HEAVY_TOKENS or message_count >= VERY_HEAVY_MESSAGES:
        return "very_heavy"
    if est_tokens >= HEAVY_TOKENS or message_count >= HEAVY_MESSAGES:
        return "heavy"
    return "ok"


def _extract_text(content: dict | None) -> str:
    if not isinstance(content, dict):
        return ""
    chunks: list[str] = []
    for part in content.get("parts") or []:
        if isinstance(part, str):
            chunks.append(part)
        elif isinstance(part, dict) and isinstance(part.get("text"), str):
            chunks.append(part["text"])
    for key in ("text", "result"):
        value = content.get(key)
        if isinstance(value, str):
            chunks.append(value)
    for thought in content.get("thoughts") or []:
        if isinstance(thought, dict) and isinstance(thought.get("content"), str):
            chunks.append(thought["content"])
    return "\n".join(c for c in chunks if c)


def _active_path(mapping: dict, current_node: str | None) -> list[dict]:
    """Walk from the current leaf back to the root so edited/regenerated branches are skipped."""
    if not mapping:
        return []
    node_id = current_node if current_node in mapping else None
    if node_id is None:
        leaves = [nid for nid, node in mapping.items() if not node.get("children")]

        def _leaf_time(nid: str) -> float:
            msg = (mapping[nid] or {}).get("message") or {}
            return float(msg.get("create_time") or 0)

        node_id = max(leaves, key=_leaf_time) if leaves else next(iter(mapping))

    path: list[dict] = []
    seen: set[str] = set()
    while node_id and node_id in mapping and node_id not in seen:
        seen.add(node_id)
        node = mapping[node_id] or {}
        path.append(node)
        node_id = node.get("parent")
    path.reverse()
    return path


def _parse_export_entry(entry: dict) -> Conversation:
    mapping = entry.get("mapping") or {}
    messages: list[Message] = []
    for node in _active_path(mapping, entry.get("current_node")):
        msg = node.get("message")
        if not isinstance(msg, dict):
            continue
        role = ((msg.get("author") or {}).get("role")) or "unknown"
        text = _extract_text(msg.get("content"))
        if not text.strip():
            continue
        messages.append(Message(role=role, text=text, create_time=msg.get("create_time")))
    return Conversation(
        title=entry.get("title") or "(无标题)",
        messages=messages,
        conversation_id=str(entry.get("conversation_id") or entry.get("id") or ""),
        update_time=entry.get("update_time"),
        model=str(entry.get("default_model_slug") or ""),
    )


def _parse_export_data(data) -> list[Conversation]:
    if isinstance(data, dict) and "conversations" in data:
        data = data["conversations"]
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        raise ValueError("无法识别的导出格式：顶层应为对话数组")
    return [_parse_export_entry(item) for item in data if isinstance(item, dict)]


def load_export(path: Path) -> list[Conversation]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    return _parse_export_data(data)


def load_zip_export(path: Path) -> list[Conversation]:
    """Read conversations.json directly from a ChatGPT export zip without extracting to disk."""
    try:
        zf_ctx = zipfile.ZipFile(path, "r")
    except zipfile.BadZipFile as exc:
        raise ValueError(f"无效的 zip 压缩包：{exc}") from exc

    with zf_ctx as zf:
        matches = [
            name
            for name in zf.namelist()
            if not name.endswith("/")
            and Path(name.replace("\\", "/")).name.lower() == "conversations.json"
        ]
        if not matches:
            raise ValueError("zip 压缩包里没有找到 conversations.json")
        # Prefer the shallowest path (usually top-level conversations.json).
        target = min(matches, key=lambda n: (n.count("/"), len(n)))
        raw = zf.read(target).decode("utf-8-sig")
    data = json.loads(raw)
    return _parse_export_data(data)


def load_plain_text(path: Path) -> Conversation:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    markers = len(PLAIN_TEXT_MARKERS.findall(text))
    return Conversation(
        title=path.name,
        messages=[Message(role="mixed", text=text)],
        message_count_override=markers if markers else None,
    )


def load_any(path: Path) -> list[Conversation]:
    suffix = path.suffix.lower()
    if suffix == ".zip":
        return load_zip_export(path)
    if suffix == ".json":
        return load_export(path)
    return [load_plain_text(path)]


def rank_conversations(conversations: list[Conversation]) -> list[Conversation]:
    return sorted(conversations, key=lambda c: (c.est_tokens, c.message_count), reverse=True)
