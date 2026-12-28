"""Compare two browser/probe.js JSON reports to verify whether a fix helped."""

from __future__ import annotations

# (json_key, Chinese label, unit, higher_is_better)
COMPARE_METRICS = (
    ("chars_per_sec", "输出速度", "字/秒", True),
    ("max_gap_ms", "最长停顿", "ms", False),
    ("stall_count", "停顿次数", "次", False),
    ("blocked_ratio", "主线程阻塞", "", False),
    ("avg_fps", "平均帧率", "fps", True),
    ("dom_nodes", "DOM 节点", "个", False),
    ("messages", "消息条数", "条", False),
    ("js_heap_mb", "JS 内存", "MB", False),
)


def _num(report: dict, key: str) -> float | None:
    value = report.get(key)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def compare_reports(before: dict, after: dict) -> dict:
    """Compute metric deltas between before/after probe reports and summarize outcome."""
    rows: list[dict] = []
    improved = 0
    regressed = 0

    for key, label, unit, higher_is_better in COMPARE_METRICS:
        old = _num(before, key)
        new = _num(after, key)
        if old is None or new is None:
            continue
        delta = new - old
        pct = None if old == 0 else round((delta / abs(old)) * 100.0, 1)
        if abs(delta) < 1e-9:
            status = "unchanged"
        else:
            better = (delta > 0) if higher_is_better else (delta < 0)
            status = "improved" if better else "regressed"
            if better:
                improved += 1
            else:
                regressed += 1
        rows.append({
            "key": key,
            "label": label,
            "unit": unit,
            "before": round(old, 3),
            "after": round(new, 3),
            "delta": round(delta, 3),
            "delta_pct": pct,
            "status": status,
        })

    if improved > regressed:
        summary = f"整体有改善（{improved} 项变好，{regressed} 项变差）。"
    elif regressed > improved:
        summary = f"整体未见改善（{improved} 项变好，{regressed} 项变差）。"
    elif improved == 0 and regressed == 0:
        summary = "核心指标无明显变化。"
    else:
        summary = f"各项指标互有升降（{improved} 项变好，{regressed} 项变差）。"

    warnings: list[str] = []
    if before.get("tab_hidden_during_run") or after.get("tab_hidden_during_run"):
        warnings.append("其中至少一份报告在采样期间切到过后台，帧率对比仅供参考。")

    return {
        "metrics": rows,
        "improved": improved,
        "regressed": regressed,
        "summary": summary,
        "warnings": warnings,
    }


def format_compare_markdown(result: dict) -> str:
    """Format compare_reports output as a concise Markdown table."""
    status_labels = {"improved": "变好", "regressed": "变差", "unchanged": "无变化"}
    lines = [
        "### gpt-lag-doctor 采样对比",
        "",
        "| 指标 | 优化前 | 优化后 | 变化 | 结果 |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    for row in result["metrics"]:
        unit = row["unit"]
        pct = "" if row["delta_pct"] is None else f" ({row['delta_pct']:+.1f}%)"
        lines.append(
            f"| {row['label']} | {row['before']:g}{unit} | {row['after']:g}{unit} | "
            f"{row['delta']:+g}{unit}{pct} | {status_labels[row['status']]} |"
        )
    lines.append("")
    lines.append(f"结论：{result['summary']}")
    for warn in result["warnings"]:
        lines.append(f"\n> 注意：{warn}")
    return "\n".join(lines)
