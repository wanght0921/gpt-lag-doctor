"""Rule-based diagnosis that combines network, service status, browser probe and context size."""

from __future__ import annotations

from dataclasses import dataclass, field

from .conversations import Conversation
from .net import ProbeResult
from .status import StatusReport

REPORT_THRESHOLD = 20


@dataclass
class Cause:
    cause_id: str
    title: str
    score: int = 0
    evidence: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)

    def add(self, points: int, evidence: str) -> None:
        self.score = min(100, self.score + points)
        self.evidence.append(evidence)

    def to_dict(self) -> dict:
        return {
            "id": self.cause_id,
            "title": self.title,
            "score": self.score,
            "evidence": self.evidence,
            "actions": self.actions,
        }


def _num(report: dict | None, key: str):
    if not report:
        return None
    value = report.get(key)
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _check_extension_or_memory(browser: dict | None) -> Cause:
    cause = Cause(
        "EXTENSION_OR_MEMORY",
        "浏览器扩展干扰或标签页内存异常（对话并不长，但主线程/内存偏高）",
        actions=[
            "打开无痕窗口只登录 ChatGPT 测一次，排查翻译、Grammarly、广告拦截等扩展冲突",
            "Chrome 按 Shift+Esc 检查该标签页内存和 CPU，刷新或重启浏览器后再对比",
        ],
    )
    messages = _num(browser, "messages")
    blocked = _num(browser, "blocked_ratio")
    heap = _num(browser, "js_heap_mb")
    if messages is None or messages >= 20:
        return cause
    if blocked is not None and blocked >= 0.25:
        cause.add(45, f"当前只有 {int(messages)} 条消息，但主线程仍有 {blocked:.0%} 被长任务占用")
    if heap is not None and heap >= 500:
        cause.add(35, f"当前只有 {int(messages)} 条消息，但标签页 JS 内存已达 {int(heap)} MB")
    return cause


def _check_frontend(browser: dict | None, worst: Conversation | None) -> Cause:
    cause = Cause(
        "FRONTEND_RENDER",
        "浏览器前端渲染卡顿（对话太长，页面每出一个字都要重排整页）",
        actions=[
            "新开一个对话继续：先运行 `gpt-lag-doctor handoff` 生成交接内容，贴进新对话",
            "临时缓解：在当前页面控制台运行 `gpt-lag-doctor script lite --copy`，长期生效可装 `browser/chatgpt-lite-mode.user.js`",
            "关掉同时打开的其他 ChatGPT 标签页，暂时停用 Grammarly、翻译类扩展后对比",
            "Chrome 按 Shift+Esc 打开任务管理器，看该标签页内存和 CPU 是否明显偏高",
        ],
    )
    blocked = _num(browser, "blocked_ratio")
    fps = _num(browser, "avg_fps")
    nodes = _num(browser, "dom_nodes")
    messages = _num(browser, "messages")
    heap = _num(browser, "js_heap_mb")

    # Avoid double-blaming long DOM when the thread is clearly tiny.
    if messages is not None and messages < 20 and (nodes is None or nodes < 8000):
        return cause

    if blocked is not None:
        if blocked >= 0.5:
            cause.add(50, f"采样期间主线程有 {blocked:.0%} 的时间被长任务占用")
        elif blocked >= 0.25:
            cause.add(30, f"采样期间主线程有 {blocked:.0%} 的时间被长任务占用")
    if fps is not None and not (browser or {}).get("tab_hidden_during_run"):
        if fps < 15:
            cause.add(25, f"页面平均帧率只有 {fps:g} fps")
        elif fps < 30:
            cause.add(10, f"页面平均帧率 {fps:g} fps，低于流畅水平")
    if nodes is not None:
        if nodes >= 20000:
            cause.add(20, f"页面有 {int(nodes):,} 个 DOM 节点")
        elif nodes >= 8000:
            cause.add(10, f"页面有 {int(nodes):,} 个 DOM 节点")
    if messages is not None:
        if messages >= 120:
            cause.add(15, f"当前页面加载了 {int(messages)} 条消息")
        elif messages >= 50:
            cause.add(8, f"当前页面加载了 {int(messages)} 条消息")
    if heap is not None:
        if heap >= 1000:
            cause.add(15, f"标签页 JS 内存约 {int(heap)} MB")
        elif heap >= 500:
            cause.add(8, f"标签页 JS 内存约 {int(heap)} MB")
    if worst is not None and worst.level == "very_heavy" and cause.score > 0:
        cause.add(10, f"导出记录里最大的对话约 {worst.est_tokens:,} tokens")
    return cause


def _check_long_context(browser: dict | None, worst: Conversation | None) -> Cause:
    cause = Cause(
        "LONG_CONTEXT",
        "单个对话上下文过长（每次回复都要处理整段历史，服务端也会变慢）",
        actions=[
            "让旧对话先写一份交接摘要，再在新对话里继续（`gpt-lag-doctor handoff` 会给出提示词）",
            "不同主题分开开对话，大段代码或文档用附件或分段发送",
        ],
    )
    if worst is not None:
        if worst.level == "very_heavy":
            cause.add(45, f"对话「{worst.title}」约 {worst.est_tokens:,} tokens / {worst.message_count} 条消息")
        elif worst.level == "heavy":
            cause.add(25, f"对话「{worst.title}」约 {worst.est_tokens:,} tokens / {worst.message_count} 条消息")
    messages = _num(browser, "messages")
    if messages is not None and messages >= 80:
        cause.add(15, f"浏览器采样显示当前对话已有 {int(messages)} 条消息")
    return cause


def _check_network(net: list[ProbeResult] | None, browser: dict | None) -> Cause:
    cause = Cause(
        "NETWORK",
        "网络链路慢或不稳定（延迟高、丢包，或代理缓冲了流式数据）",
        actions=[
            "先在同一网络下打开其他网站对比，确认是不是整体网络问题",
            "如果使用代理，检查代理软件是否开启了会缓冲流式响应的功能，或换一个更稳定的网络环境",
            "换一个浏览器或关闭无痕窗口外的扩展再测，排除本机拦截",
        ],
    )
    if net:
        if all(r.failure_rate >= 1.0 for r in net):
            cause.add(90, "所有 OpenAI 相关地址都连接失败")
            return cause
        main = next((r for r in net if r.key == "chatgpt"), net[0])
        median = main.median_ms
        if median is not None:
            if median >= 2000:
                cause.add(40, f"{main.name} 首字节中位耗时 {median:.0f} ms")
            elif median >= 1000:
                cause.add(25, f"{main.name} 首字节中位耗时 {median:.0f} ms")
        if main.failure_rate >= 0.4:
            cause.add(40, f"{main.name} 失败率 {main.failure_rate:.0%}")
        elif main.failure_rate >= 0.2:
            cause.add(20, f"{main.name} 失败率 {main.failure_rate:.0%}")
        jitter = main.jitter_ms
        if jitter is not None and jitter >= 1500:
            cause.add(15, f"{main.name} 延迟抖动 {jitter:.0f} ms")
        tls_timeouts = main.error_kinds.get("tls_timeout", 0)
        if tls_timeouts >= 1 and main.failure_rate >= 0.4 and median is not None and median < 1000:
            cause.add(
                15,
                f"连上时中位耗时正常（{median:.0f} ms），但有 {tls_timeouts} 次在 TLS 握手阶段超时，疑似中转链路丢包，建议换非同系地区节点或更换代理服务商",
            )

    if browser and browser.get("streaming_detected"):
        max_gap = _num(browser, "max_gap_ms") or 0
        per_event = _num(browser, "chars_per_event") or 0
        blocked = _num(browser, "blocked_ratio")
        stall_count = _num(browser, "stall_count") or 0
        if max_gap >= 3000 and per_event >= 30 and (blocked is None or blocked < 0.15):
            cause.add(30, f"文字成块到达（每次约 {per_event:g} 字），最长停顿 {max_gap:.0f} ms，浏览器却很空闲")
        elif stall_count >= 3 and (blocked is None or blocked < 0.15):
            cause.add(20, f"20 秒采样内出现 {int(stall_count)} 次 ≥1.5 秒停顿，浏览器却很空闲")
    return cause


def _check_service(status: StatusReport | None) -> Cause:
    cause = Cause(
        "SERVICE_DEGRADED",
        "OpenAI 服务端正在降级或故障",
        actions=[
            "打开 https://status.openai.com 查看事件进展，等官方恢复",
            "临时换一个模型，或改用其他时段使用",
        ],
    )
    if status is None or status.error:
        return cause
    if status.indicator in {"major", "critical"}:
        cause.add(60, f"状态页总体状态：{status.description}（{status.indicator}）")
    elif status.indicator == "minor":
        cause.add(25, f"状态页总体状态：{status.description}（minor）")
    related = status.chatgpt_related
    if related:
        worst_state = "major_outage" if any(s == "major_outage" for _, s in related) else (
            "partial_outage" if any(s == "partial_outage" for _, s in related) else "degraded_performance"
        )
        names = "、".join(f"{n}（{s}）" for n, s in related)
        cause.add(40 if worst_state != "degraded_performance" else 25, f"ChatGPT 相关组件异常：{names}")
    return cause


def _check_server_throttle(net: list[ProbeResult] | None, browser: dict | None) -> Cause:
    cause = Cause(
        "SERVER_SLOW_OR_THROTTLED",
        "服务端出字慢（模型负载高、高强度使用后被限速，或被切到了更慢的模型档位）",
        actions=[
            "在模型选择器里换一个模型再问同一个问题，对比速度",
            "留意界面是否提示已达到用量上限；限速按账号计算，换网络节点解决不了，通常要等额度窗口恢复",
            "有 API Key 的话运行 `gpt-lag-doctor bench --model <模型名>` 对比模型本身的出字速度",
            "新开对话再测一次，排除长上下文的影响",
        ],
    )
    if not browser or not browser.get("streaming_detected"):
        return cause
    cps = _num(browser, "chars_per_sec")
    blocked = _num(browser, "blocked_ratio")
    fps = _num(browser, "avg_fps")
    max_gap = _num(browser, "max_gap_ms") or 0
    idle_browser = (blocked is None or blocked < 0.15) and (fps is None or fps >= 30)
    if cps is not None and cps < 8 and idle_browser and max_gap < 3000:
        cause.add(55, f"文字匀速到达但只有 {cps:g} 字/秒，浏览器空闲")
        if net:
            main = next((r for r in net if r.key == "chatgpt"), net[0])
            if main.median_ms is not None and main.median_ms < 800 and main.failure_rate == 0:
                cause.add(15, f"网络正常（{main.name} 中位 {main.median_ms:.0f} ms，无失败）")
    return cause


def worst_conversation(conversations: list[Conversation] | None) -> Conversation | None:
    if not conversations:
        return None
    return max(conversations, key=lambda c: (c.est_tokens, c.message_count))


def collect_warnings(browser: dict | None) -> list[str]:
    warnings: list[str] = []
    if browser:
        if browser.get("tab_hidden_during_run"):
            warnings.append("浏览器采样期间标签页曾切到后台，帧率已降频且不参与判定，建议保持前台重测。")
        if not browser.get("streaming_detected"):
            warnings.append("浏览器采样期间未检测到正在输出的回答，速度与停顿结论仅供参考。")
    return warnings


def diagnose(
    net: list[ProbeResult] | None = None,
    status: StatusReport | None = None,
    browser: dict | None = None,
    conversations: list[Conversation] | None = None,
) -> list[Cause]:
    worst = worst_conversation(conversations)
    causes = [
        _check_frontend(browser, worst),
        _check_extension_or_memory(browser),
        _check_long_context(browser, worst),
        _check_network(net, browser),
        _check_service(status),
        _check_server_throttle(net, browser),
    ]
    ranked = sorted((c for c in causes if c.score >= REPORT_THRESHOLD), key=lambda c: c.score, reverse=True)
    return ranked


def format_diagnose_markdown(
    *,
    version: str,
    causes: list[Cause],
    net: list[ProbeResult] | None = None,
    status: StatusReport | None = None,
    browser: dict | None = None,
    warnings: list[str] | None = None,
) -> str:
    """Format diagnostic findings as a concise, paste-ready Markdown report."""
    lines = [f"### gpt-lag-doctor {version} 诊断报告", ""]
    if net:
        lines.append("| 网络目标 | 中位 | p90 | 抖动 | 失败 |")
        lines.append("| --- | ---: | ---: | ---: | ---: |")
        for r in net:
            med = "-" if r.median_ms is None else f"{r.median_ms:.0f} ms"
            p90 = "-" if r.p90_ms is None else f"{r.p90_ms:.0f} ms"
            jit = "-" if r.jitter_ms is None else f"{r.jitter_ms:.0f} ms"
            lines.append(f"| {r.name} | {med} | {p90} | {jit} | {len(r.errors)}/{r.attempts} |")
        lines.append("")
    if status and not status.error:
        lines.append(f"OpenAI 状态：{status.description or status.indicator}（`{status.indicator}`）")
        lines.append("")
    if browser:
        metrics = []
        for label, key, unit in (
            ("输出速度", "chars_per_sec", " 字/秒"),
            ("最长停顿", "max_gap_ms", " ms"),
            ("主线程阻塞", "blocked_ratio", ""),
            ("平均帧率", "avg_fps", " fps"),
            ("DOM 节点", "dom_nodes", ""),
            ("消息条数", "messages", ""),
            ("JS 内存", "js_heap_mb", " MB"),
        ):
            val = _num(browser, key)
            if val is not None:
                metrics.append(f"{label} `{val:g}{unit}`")
        if metrics:
            lines.append("浏览器采样：" + "、".join(metrics))
            lines.append("")
    for warn in warnings or []:
        lines.append(f"> 注意：{warn}")
        lines.append("")
    if not causes:
        lines.append("没有找到明确的变慢原因。")
        return "\n".join(lines)
    lines.append("| 排名 | 可能原因 | 把握度 | 主要依据 |")
    lines.append("| ---: | --- | ---: | --- |")
    for idx, c in enumerate(causes, start=1):
        ev = "；".join(c.evidence).replace("|", "\\|")
        title = c.title.replace("|", "\\|")
        lines.append(f"| {idx} | {title} | {c.score} | {ev} |")
    return "\n".join(lines)
