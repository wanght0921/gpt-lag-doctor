"""Build a hand-off prompt so a bloated conversation can continue in a fresh chat."""

from __future__ import annotations

from .conversations import Conversation

ROLE_LABELS = {"user": "我", "assistant": "ChatGPT", "mixed": "对话记录"}

SUMMARY_PROMPT = (
    "请把我们这次对话整理成一份交接摘要，我要在新对话里继续。要求：\n"
    "1. 列出已经确定的结论和做过的决定；\n"
    "2. 保留关键代码、命令、参数和数字，原样给出；\n"
    "3. 列出还没解决的问题和下一步；\n"
    "4. 不要加入对话里没有出现过的信息。"
)


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    head = text[: limit // 2].rstrip()
    tail = text[-limit // 2 :].lstrip()
    return f"{head}\n\n……（中间省略 {len(text) - limit} 字）……\n\n{tail}"


def build_handoff(conv: Conversation, turns: int = 6, max_chars: int = 1500) -> str:
    dialog = [m for m in conv.messages if m.role in {"user", "assistant", "mixed"}]
    recent = dialog[-turns * 2 :] if turns > 0 else []

    lines = [
        "# 续聊交接",
        "",
        f"原对话：{conv.title}",
        f"原对话规模：约 {conv.est_tokens:,} tokens，{conv.message_count} 条消息",
        "",
        "## 第一步：在旧对话里发送",
        "",
        "```text",
        SUMMARY_PROMPT,
        "```",
        "",
        "## 第二步：新开对话，粘贴下面的内容",
        "",
        "```text",
        "下面是我和你之前一段对话的交接材料。请先读完，再接着最后的问题继续，不用复述已有结论。",
        "",
        "【旧对话摘要】",
        "（把第一步得到的摘要贴在这里）",
        "",
        "【最近几轮原文】",
    ]
    for msg in recent:
        label = ROLE_LABELS.get(msg.role, msg.role)
        lines.append(f"{label}：{_clip(msg.text, max_chars)}")
        lines.append("")
    lines.extend([
        "【接下来要做的事】",
        "（在这里写新问题）",
        "```",
        "",
    ])
    return "\n".join(lines)
