"""Command-line interface for gpt-lag-doctor."""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
from pathlib import Path

from . import __version__
from .assets import SCRIPT_FILES, build_bookmarklet, load_script, read_clipboard, write_clipboard
from .bench import DEFAULT_BASE_URL, DEFAULT_PROMPT, run_bench
from .compare import compare_reports, format_compare_markdown
from .conversations import LEVEL_LABELS, Conversation, load_any, rank_conversations
from .diagnose import collect_warnings, diagnose, format_diagnose_markdown, worst_conversation
from .handoff import build_handoff
from .net import build_opener_for_proxy, compare_proxies, describe_proxies, measure_download, run_net_check
from .status import INDICATOR_LABELS, STATUS_LABELS, StatusReport, fetch_status


def _fmt_ms(value) -> str:
    return "-" if value is None else f"{value:.0f} ms"


def _print_net(results, proxies: dict) -> None:
    print("[网络]")
    if proxies:
        print("  当前代理：" + "，".join(f"{k}={v}" for k, v in proxies.items()))
    else:
        print("  当前代理：未检测到系统 HTTP 代理（直连或 TUN 虚拟网卡模式）")
    for r in results:
        print(
            f"  {r.name:<12} 中位 {_fmt_ms(r.median_ms):>8}  p90 {_fmt_ms(r.p90_ms):>8}  "
            f"抖动 {_fmt_ms(r.jitter_ms):>8}  失败 {len(r.errors)}/{r.attempts}"
        )
        if r.errors:
            print(f"    最近错误：{r.errors[-1]}")


def _print_proxy_comparison(entries: list[dict]) -> None:
    print("[代理节点对比（目标：chatgpt.com，按失败率与延迟排序）]")
    for idx, entry in enumerate(entries, start=1):
        r = entry["result"]
        if entry["error"]:
            print(f"  {idx}. {entry['proxy']:<28} 不可用：{entry['error']}")
            continue
        print(
            f"  {idx}. {entry['proxy']:<28} 中位 {_fmt_ms(r.median_ms):>8}  "
            f"p90 {_fmt_ms(r.p90_ms):>8}  抖动 {_fmt_ms(r.jitter_ms):>8}  "
            f"失败 {len(r.errors)}/{r.attempts}"
        )
        if r.errors:
            print(f"     最近错误：{r.errors[-1]}")
    best = next((e for e in entries if not e["error"] and e["result"].failure_rate < 1.0), None)
    if best:
        print(f"\n建议优先使用：{best['proxy']}")


def _print_status(report: StatusReport) -> None:
    print("[OpenAI 服务状态]")
    if report.error:
        print(f"  {report.error}")
        return
    label = INDICATOR_LABELS.get(report.indicator, report.indicator)
    print(f"  总体：{report.description or label}（{label}）")
    for name, state in report.degraded_components:
        print(f"  组件异常：{name} - {STATUS_LABELS.get(state, state)}")
    for inc in report.incidents:
        print(f"  进行中事件：{inc['name']}（{inc['status']}，开始于 {inc['created_at']}）")


def _print_browser(report: dict) -> None:
    print("[浏览器采样]")
    pairs = [
        ("输出速度", report.get("chars_per_sec"), "字/秒"),
        ("最长停顿", report.get("max_gap_ms"), "ms"),
        ("停顿次数", report.get("stall_count"), "次"),
        ("主线程阻塞", report.get("blocked_ratio"), ""),
        ("平均帧率", report.get("avg_fps"), "fps"),
        ("DOM 节点", report.get("dom_nodes"), "个"),
        ("消息条数", report.get("messages"), "条"),
        ("JS 内存", report.get("js_heap_mb"), "MB"),
    ]
    print("  " + "，".join(f"{k} {v}{u}" for k, v, u in pairs if v is not None))


def _print_conversations(convs: list[Conversation], top: int) -> None:
    ranked = rank_conversations(convs)
    print(f"[对话体量] 共 {len(convs)} 个对话，按估算 tokens 排序（前 {min(top, len(ranked))} 个）：")
    for idx, conv in enumerate(ranked[:top], start=1):
        print(
            f"  {idx:>2}. [{LEVEL_LABELS[conv.level]}] {conv.title[:40]}  "
            f"约 {conv.est_tokens:,} tokens / {conv.message_count} 条消息 / {conv.char_count:,} 字符"
        )


def _parse_browser_report_text(raw: str) -> dict:
    data = json.loads(raw.lstrip("\ufeff"))
    if not isinstance(data, dict):
        raise ValueError("浏览器报告应为 JSON 对象")
    return data


def _load_browser_report(arg: str) -> dict:
    if arg == "-":
        return _parse_browser_report_text(sys.stdin.read())
    path = Path(arg)
    return _parse_browser_report_text(path.read_text(encoding="utf-8-sig"))


def _print_download(label: str, dl: dict) -> None:
    if dl["error"]:
        print(f"  下载测速（{label}）：失败 [{dl['error_kind']}] {dl['error']}")
    else:
        print(
            f"  下载测速（{label}）：TTFB {_fmt_ms(dl['ttfb_ms'])}，"
            f"总耗时 {_fmt_ms(dl['total_ms'])}，速度 {dl['mbps']} Mbps（{dl['bytes']:,} B）"
        )


def cmd_net(args) -> int:
    if args.proxy:
        entries = compare_proxies(args.proxy, samples=args.samples, timeout=args.timeout)
        if args.download:
            for e in entries:
                if e["error"]:
                    e["download"] = None
                    continue
                opener = build_opener_for_proxy(e["proxy"])
                e["download"] = measure_download(timeout=max(args.timeout, 15.0), opener=opener)
        if args.format == "json":
            print(json.dumps({
                "mode": "compare_proxies",
                "results": [
                    {
                        "rank": i,
                        "proxy": e["proxy"],
                        "error": e["error"],
                        **({"download": e["download"]} if args.download else {}),
                        **e["result"].to_dict(),
                    }
                    for i, e in enumerate(entries, start=1)
                ],
            }, ensure_ascii=False, indent=2))
        else:
            _print_proxy_comparison(entries)
            if args.download:
                print()
                for e in entries:
                    if e.get("download") is not None:
                        _print_download(e["proxy"], e["download"])
        return 0

    results = run_net_check(samples=args.samples, timeout=args.timeout)
    dl = measure_download(timeout=max(args.timeout, 15.0)) if args.download else None
    if args.format == "json":
        payload = {"proxies": describe_proxies(), "results": [r.to_dict() for r in results]}
        if dl is not None:
            payload["download"] = dl
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        _print_net(results, describe_proxies())
        if dl is not None:
            _print_download("当前链路", dl)
    return 0


def cmd_status(args) -> int:
    report = fetch_status(timeout=args.timeout)
    if args.format == "json":
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        _print_status(report)
    return 0 if not report.error else 2


def cmd_script(args) -> int:
    try:
        if args.bookmarklet:
            content = build_bookmarklet(args.name)
            label = f"{SCRIPT_FILES[args.name]} 书签脚本"
        else:
            content = load_script(args.name)
            label = SCRIPT_FILES[args.name]
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    if args.copy:
        try:
            write_clipboard(content)
        except RuntimeError as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 2
        if args.bookmarklet:
            print(f"已把 {label} 复制到剪贴板，在浏览器新建书签并把网址栏粘贴为该内容即可一键切换。")
        else:
            print(f"已把 {label} 复制到剪贴板，切到 chatgpt.com 按 F12 打开 Console 粘贴回车即可。")
        return 0
    print(content, end="" if content.endswith("\n") else "\n")
    return 0


def cmd_compare(args) -> int:
    try:
        before = _load_browser_report(args.before)
        after = _load_browser_report(args.after)
    except (OSError, ValueError) as exc:
        print(f"错误：读取对比报告失败：{exc}", file=sys.stderr)
        return 2
    result = compare_reports(before, after)
    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.format == "markdown":
        print(format_compare_markdown(result))
        return 0
    status_labels = {"improved": "变好", "regressed": "变差", "unchanged": "无变化"}
    print("[采样对比]")
    for row in result["metrics"]:
        unit = row["unit"]
        pct = "" if row["delta_pct"] is None else f" ({row['delta_pct']:+.1f}%)"
        print(
            f"  {row['label']:<8} {row['before']:g}{unit} -> {row['after']:g}{unit}  "
            f"变化 {row['delta']:+g}{unit}{pct}  [{status_labels[row['status']]}]"
        )
    print(f"\n结论：{result['summary']}")
    for warn in result["warnings"]:
        print(f"[注意] {warn}")
    return 0


def cmd_context(args) -> int:
    try:
        convs = load_any(args.file)
    except (OSError, ValueError) as exc:
        print(f"错误：读取 {args.file} 失败：{exc}", file=sys.stderr)
        return 2
    if args.format == "json":
        ranked = rank_conversations(convs)
        print(json.dumps([
            {
                "rank": i,
                "title": c.title,
                "level": c.level,
                "est_tokens": c.est_tokens,
                "messages": c.message_count,
                "chars": c.char_count,
            }
            for i, c in enumerate(ranked[: args.top], start=1)
        ], ensure_ascii=False, indent=2))
    else:
        _print_conversations(convs, args.top)
        print("\n说明：tokens 为估算值（误差约 30%），用于发现过长的对话。超过 3 万偏重，超过 10 万过重。")
    return 0


def cmd_handoff(args) -> int:
    try:
        convs = rank_conversations(load_any(args.file))
    except (OSError, ValueError) as exc:
        print(f"错误：读取 {args.file} 失败：{exc}", file=sys.stderr)
        return 2
    if not convs:
        print("错误：文件里没有找到对话", file=sys.stderr)
        return 2
    if args.title:
        matched = [c for c in convs if args.title.lower() in c.title.lower()]
        if not matched:
            print(f"错误：没有标题包含「{args.title}」的对话", file=sys.stderr)
            return 2
        conv = matched[0]
    else:
        if not 1 <= args.pick <= len(convs):
            print(f"错误：--pick 应在 1 到 {len(convs)} 之间（序号见 context 命令）", file=sys.stderr)
            return 2
        conv = convs[args.pick - 1]
    text = build_handoff(conv, turns=args.turns, max_chars=args.max_chars)
    if args.output:
        args.output.write_text(text, encoding="utf-8")
        print(f"已写入 {args.output}")
    else:
        print(text)
    return 0


def cmd_bench(args) -> int:
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        print("错误：请先设置环境变量 OPENAI_API_KEY（使用你自己的 API Key）", file=sys.stderr)
        return 2
    rows = []
    for model in args.model:
        for _ in range(args.runs):
            res = run_bench(model, api_key, base_url=args.base_url, prompt=args.prompt, max_tokens=args.max_tokens, timeout=args.timeout)
            rows.append(res)
    if args.format == "json":
        print(json.dumps([r.to_dict() for r in rows], ensure_ascii=False, indent=2))
    else:
        print("[API 出字速度对比]（与网页端不完全一致，用于判断模型本身快慢）")
        for r in rows:
            if r.error:
                print(f"  {r.model:<24} 失败：{r.error}")
                continue
            tps = r.tokens_per_sec
            est = "（估算）" if r.tokens_estimated else ""
            print(
                f"  {r.model:<24} 首字 {_fmt_ms(r.ttft_ms):>8}  总耗时 {_fmt_ms(r.total_ms):>9}  "
                f"速度 {('-' if tps is None else f'{tps:.1f}')} tokens/秒{est}"
            )
    return 0 if all(r.error is None for r in rows) else 1


def cmd_diagnose(args) -> int:
    if args.browser_report and args.clipboard:
        print("错误：--browser-report 与 --clipboard 不能同时使用", file=sys.stderr)
        return 2

    browser = None
    convs = None
    if args.clipboard:
        try:
            browser = _parse_browser_report_text(read_clipboard())
        except (RuntimeError, ValueError) as exc:
            print(f"错误：从剪贴板读取浏览器报告失败：{exc}", file=sys.stderr)
            return 2
    elif args.browser_report:
        try:
            browser = _load_browser_report(args.browser_report)
        except (OSError, ValueError) as exc:
            print(f"错误：读取浏览器报告失败：{exc}", file=sys.stderr)
            return 2
    if args.export:
        try:
            convs = load_any(args.export)
        except (OSError, ValueError) as exc:
            print(f"错误：读取对话导出失败：{exc}", file=sys.stderr)
            return 2

    net = None if args.no_net else run_net_check(samples=args.samples, timeout=args.timeout)
    status = None if args.no_status else fetch_status(timeout=args.timeout)
    causes = diagnose(net=net, status=status, browser=browser, conversations=convs)
    warnings = collect_warnings(browser)

    if args.format == "json":
        payload = {
            "version": __version__,
            "proxies": describe_proxies(),
            "net": [r.to_dict() for r in net] if net else None,
            "status": status.to_dict() if status else None,
            "browser": browser,
            "warnings": warnings,
            "largest_conversation": None,
            "causes": [c.to_dict() for c in causes],
        }
        worst = worst_conversation(convs)
        if worst is not None:
            payload["largest_conversation"] = {
                "title": worst.title,
                "est_tokens": worst.est_tokens,
                "messages": worst.message_count,
                "level": worst.level,
            }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.format == "markdown":
        print(
            format_diagnose_markdown(
                version=__version__,
                causes=causes,
                net=net,
                status=status,
                browser=browser,
                warnings=warnings,
            )
        )
        return 0

    print(f"gpt-lag-doctor {__version__} 诊断报告")
    print("=" * 40)
    if net is not None:
        _print_net(net, describe_proxies())
    if status is not None:
        _print_status(status)
    if browser is not None:
        _print_browser(browser)
    if convs is not None:
        _print_conversations(convs, 3)
    for warn in warnings:
        print(f"\n[注意] {warn}")
    print()
    if not causes:
        print("没有找到明确的变慢原因。")
        if browser is None:
            print("建议在网页变慢时运行 `gpt-lag-doctor script probe --copy` 采样，再执行 `gpt-lag-doctor diagnose --clipboard`。")
        return 0
    print("可能原因（按把握度排序）：")
    for idx, cause in enumerate(causes, start=1):
        print(f"\n{idx}. {cause.title}  [把握度 {cause.score}]")
        for ev in cause.evidence:
            print(f"   依据：{ev}")
        for act in cause.actions:
            print(f"   建议：{act}")
    if browser is None:
        print("\n提示：没有提供浏览器采样，前端卡顿和服务端限速无法区分。可运行 `gpt-lag-doctor script probe --copy` 采样后用 `--clipboard` 传入。")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gpt-lag-doctor",
        description="诊断 ChatGPT 网页端出字变慢的原因：前端渲染、扩展干扰、长上下文、网络、服务降级或服务端限速。",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    def add_common(p, net_opts: bool = True):
        p.add_argument("--format", choices=["text", "json"], default="text", help="输出格式")
        if net_opts:
            p.add_argument("--timeout", type=float, default=10.0, help="单次请求超时秒数")

    p_diag = sub.add_parser("diagnose", help="综合诊断（默认命令）")
    p_diag.add_argument("--format", choices=["text", "json", "markdown"], default="text", help="输出格式")
    p_diag.add_argument("--timeout", type=float, default=10.0, help="单次请求超时秒数")
    p_diag.add_argument("--browser-report", help="probe.js 生成的 JSON 报告路径，或 - 从标准输入读取")
    p_diag.add_argument("--clipboard", action="store_true", help="直接从系统剪贴板读取 probe.js 输出的 JSON 报告")
    p_diag.add_argument("--export", type=Path, help="ChatGPT 导出的 .zip / conversations.json 或复制的对话文本")
    p_diag.add_argument("--samples", type=int, default=5, help="每个地址的测速次数")
    p_diag.add_argument("--no-net", action="store_true", help="跳过网络测速")
    p_diag.add_argument("--no-status", action="store_true", help="跳过官方状态页检查")
    p_diag.set_defaults(func=cmd_diagnose)

    p_net = sub.add_parser("net", help="测量当前网络延迟，或用 --proxy 对比多个代理节点")
    add_common(p_net)
    p_net.add_argument("--samples", type=int, default=5, help="每个地址或节点的测速次数")
    p_net.add_argument(
        "--proxy",
        action="append",
        default=[],
        metavar="URL",
        help="对比候选节点（可重复传入，支持 direct、default 或 http://127.0.0.1:7890）",
    )
    p_net.add_argument(
        "--download",
        action="store_true",
        help="附带一次 Cloudflare 2 MB 下载测速，报告 TTFB 与实际带宽（Mbps）",
    )
    p_net.set_defaults(func=cmd_net)

    p_status = sub.add_parser("status", help="读取 OpenAI 官方状态页")
    add_common(p_status)
    p_status.set_defaults(func=cmd_status)

    p_script = sub.add_parser("script", help="输出或复制浏览器采样/提速脚本")
    p_script.add_argument("name", choices=["probe", "lite", "userscript", "usercss"], help="脚本类型")
    p_script.add_argument("--bookmarklet", action="store_true", help="输出可拖入浏览器书签栏的一键 javascript: 链接（仅支持 lite）")
    p_script.add_argument("--copy", action="store_true", help="直接复制到系统剪贴板")
    p_script.set_defaults(func=cmd_script)

    p_cmp = sub.add_parser("compare", help="对比两份 probe.js 报告，验证切换节点/开提速模式/开新对话是否真的变快")
    p_cmp.add_argument("--format", choices=["text", "json", "markdown"], default="text", help="输出格式")
    p_cmp.add_argument("before", help="优化前的 probe.js JSON 报告路径")
    p_cmp.add_argument("after", help="优化后的 probe.js JSON 报告路径")
    p_cmp.set_defaults(func=cmd_compare)

    p_ctx = sub.add_parser("context", help="分析对话导出（支持 .zip / .json / .txt），找出过长的对话")
    add_common(p_ctx, net_opts=False)
    p_ctx.add_argument("file", type=Path, help="export.zip、conversations.json 或复制的对话 .txt/.md")
    p_ctx.add_argument("--top", type=int, default=10, help="显示前 N 个对话")
    p_ctx.set_defaults(func=cmd_context)

    p_hand = sub.add_parser("handoff", help="为过长的对话生成新对话交接内容")
    p_hand.add_argument("file", type=Path, help="export.zip、conversations.json 或复制的对话 .txt/.md")
    p_hand.add_argument("--pick", type=int, default=1, help="选择 context 排名里的第几个对话（默认 1，最长的那个）")
    p_hand.add_argument("--title", help="按标题关键字选择对话")
    p_hand.add_argument("--turns", type=int, default=6, help="附带最近几轮原文（默认 6）")
    p_hand.add_argument("--max-chars", type=int, default=1500, help="每条消息最多保留的字数")
    p_hand.add_argument("-o", "--output", type=Path, help="写入文件而不是打印")
    p_hand.set_defaults(func=cmd_handoff)

    p_bench = sub.add_parser("bench", help="用你自己的 API Key 对比模型出字速度（可选）")
    add_common(p_bench)
    p_bench.set_defaults(timeout=60.0)
    p_bench.add_argument("--model", action="append", required=True, help="模型名，可重复传入")
    p_bench.add_argument("--runs", type=int, default=1, help="每个模型测几次")
    p_bench.add_argument("--max-tokens", type=int, default=400, help="每次最多生成多少 tokens")
    p_bench.add_argument("--prompt", default=DEFAULT_PROMPT, help="测试用提示词")
    p_bench.add_argument("--base-url", default=DEFAULT_BASE_URL, help="OpenAI 兼容接口地址")
    p_bench.set_defaults(func=cmd_bench)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    known = {"diagnose", "net", "status", "script", "compare", "context", "handoff", "bench"}
    if not argv or (argv[0] not in known and argv[0] not in {"-h", "--help", "--version"}):
        argv = ["diagnose", *argv]
    args = parser.parse_args(argv)
    return args.func(args)


def cli() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(errors="backslashreplace")
    sys.exit(main())
