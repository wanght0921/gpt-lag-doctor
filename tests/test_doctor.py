import contextlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from gpt_lag_doctor.assets import build_bookmarklet, load_script
from gpt_lag_doctor.bench import BenchResult, consume_stream, iter_sse_events
from gpt_lag_doctor.cli import main
from gpt_lag_doctor.compare import compare_reports, format_compare_markdown
from gpt_lag_doctor.conversations import (
    Conversation,
    Message,
    assess_level,
    load_any,
    load_export,
    load_plain_text,
    rank_conversations,
)
from gpt_lag_doctor.diagnose import collect_warnings, diagnose, format_diagnose_markdown
from gpt_lag_doctor.handoff import build_handoff
from gpt_lag_doctor.net import (
    ProbeResult,
    build_opener_for_proxy,
    classify_net_error,
    compare_proxies,
    describe_proxies,
    measure_download,
    run_net_check,
    sanitize_proxy_url,
)
from gpt_lag_doctor.status import parse_summary
from gpt_lag_doctor.tokens import estimate_tokens

FIXTURES = Path(__file__).parent / "fixtures"


def _load_json(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _good_net():
    return [
        ProbeResult("chatgpt", "ChatGPT 网页入口", "https://chatgpt.com/", samples_ms=[300, 320, 310, 340, 330], statuses=[403] * 5),
        ProbeResult("api", "OpenAI API", "https://api.openai.com/v1/models", samples_ms=[280, 300, 290, 310, 295], statuses=[401] * 5),
    ]


def _big_conversation(messages=240, chars_each=900):
    msgs = []
    for i in range(messages):
        role = "user" if i % 2 == 0 else "assistant"
        msgs.append(Message(role=role, text="这是很长的一段讨论内容。" * (chars_each // 12)))
    return Conversation(title="超长的项目讨论", messages=msgs)


class TestTokens(unittest.TestCase):
    def test_estimate_mixed_text(self):
        self.assertEqual(estimate_tokens(""), 0)
        self.assertEqual(estimate_tokens("你好世界"), 4)
        self.assertEqual(estimate_tokens("hello world"), 2)
        self.assertEqual(estimate_tokens("接口 latency 下降"), 6)


class TestConversations(unittest.TestCase):
    def test_load_export_follows_active_branch(self):
        convs = load_export(FIXTURES / "conversations.json")
        self.assertEqual(len(convs), 2)
        branch = convs[1]
        texts = [m.text for m in branch.messages]
        self.assertNotIn("被重新生成掉的旧回答，不应计入", texts)
        self.assertIn("print('hello')", texts)
        self.assertIn("这张图是什么", texts)
        self.assertEqual(branch.message_count, 3)

    def test_load_zip_export_and_errors(self):
        raw_json = (FIXTURES / "conversations.json").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = Path(tmp) / "export.zip"
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("nested/conversations.json", raw_json)
            convs = load_any(zip_path)
            self.assertEqual(len(convs), 2)
            self.assertEqual(convs[0].title, "周报润色")

            empty_zip = Path(tmp) / "empty.zip"
            with zipfile.ZipFile(empty_zip, "w") as zf:
                zf.writestr("user.json", "{}")
            with self.assertRaises(ValueError):
                load_any(empty_zip)

            bad_zip = Path(tmp) / "bad.zip"
            bad_zip.write_text("not a zip", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_any(bad_zip)

    def test_levels_and_ranking(self):
        self.assertEqual(assess_level(1000, 10), "ok")
        self.assertEqual(assess_level(40_000, 10), "heavy")
        self.assertEqual(assess_level(1000, 90), "heavy")
        self.assertEqual(assess_level(120_000, 10), "very_heavy")
        big = _big_conversation()
        small = load_export(FIXTURES / "conversations.json")
        ranked = rank_conversations(small + [big])
        self.assertIs(ranked[0], big)
        self.assertEqual(big.level, "very_heavy")

    def test_plain_text_marker_counting(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "chat.txt"
            path.write_text("您说：\n你好\nChatGPT 说：\n你好！\n您说：\n再见\n", encoding="utf-8")
            conv = load_plain_text(path)
            self.assertEqual(conv.message_count, 3)


class TestStatus(unittest.TestCase):
    def test_parse_summary_filters_resolved_and_flags_chatgpt(self):
        report = parse_summary(_load_json("status_degraded.json"))
        self.assertEqual(report.indicator, "minor")
        self.assertEqual(len(report.degraded_components), 2)
        self.assertEqual(len(report.incidents), 1)
        self.assertEqual([n for n, _ in report.chatgpt_related], ["Conversations", "File uploads"])


class TestNet(unittest.TestCase):
    def test_run_net_check_with_fake_measure(self):
        calls = iter([(120.0, 403, None), (None, None, "timed out"), (180.0, 403, None)])

        def fake_measure(url, timeout, opener):
            return next(calls)

        results = run_net_check(
            targets=(("chatgpt", "ChatGPT", "https://chatgpt.com/"),),
            samples=3,
            measure=fake_measure,
            sleep=lambda s: None,
        )
        r = results[0]
        self.assertEqual(r.samples_ms, [120.0, 180.0])
        self.assertAlmostEqual(r.failure_rate, 1 / 3)
        self.assertEqual(r.median_ms, 150.0)
        self.assertEqual(r.to_dict()["failures"], 1)

    def test_describe_and_sanitize_proxies_strips_credentials(self):
        proxies = describe_proxies(lambda: {"https": "http://user:secret@127.0.0.1:7890", "no": "localhost"})
        self.assertEqual(proxies, {"https": "http://127.0.0.1:7890"})
        self.assertEqual(sanitize_proxy_url("direct"), "direct")
        self.assertEqual(sanitize_proxy_url("http://u:p@127.0.0.1:8080"), "http://127.0.0.1:8080")

    def test_compare_proxies_ranks_fastest_and_rejects_socks(self):
        latencies = iter([900.0, 220.0])

        def fake_measure(url, timeout, opener):
            return next(latencies), 403, None

        entries = compare_proxies(
            ["http://u:secret@127.0.0.1:7890", "http://127.0.0.1:7891", "socks5://127.0.0.1:1080"],
            samples=1,
            measure=fake_measure,
            sleep=lambda s: None,
        )
        self.assertEqual(entries[0]["proxy"], "http://127.0.0.1:7891")
        self.assertEqual(entries[1]["proxy"], "http://127.0.0.1:7890")
        self.assertEqual(entries[2]["proxy"], "socks5://127.0.0.1:1080")
        self.assertIsNotNone(entries[2]["error"])
        with self.assertRaises(ValueError):
            build_opener_for_proxy("socks5://127.0.0.1:1080")


class TestBench(unittest.TestCase):
    def test_sse_parsing_and_speed(self):
        lines = [
            b'data: {"choices":[{"delta":{"role":"assistant"}}]}\n',
            b"\n",
            b'data: {"choices":[{"delta":{"content":"\xe6\xb0\xb4\xe5\xbe\xaa"}}]}\n',
            b'data: {"choices":[{"delta":{"content":"\xe7\x8e\xaf"}}]}\n',
            b'data: {"choices":[],"usage":{"completion_tokens":50}}\n',
            b"data: [DONE]\n",
        ]
        self.assertEqual(len(list(iter_sse_events(lines))), 4)

        ticks = iter([0.5, 9.9])
        ttft, chars, tokens, text = consume_stream(lines, start=0.0, clock=lambda: next(ticks))
        self.assertEqual(ttft, 500.0)
        self.assertEqual(chars, 3)
        self.assertEqual(tokens, 50)
        self.assertEqual(text, "水循环")

        result = BenchResult(model="m", ttft_ms=500.0, total_ms=5500.0, completion_tokens=50)
        self.assertAlmostEqual(result.tokens_per_sec, 10.0)


class TestDiagnose(unittest.TestCase):
    def test_frontend_render_ranked_first(self):
        causes = diagnose(net=_good_net(), browser=_load_json("browser_frontend.json"), conversations=[_big_conversation()])
        self.assertEqual(causes[0].cause_id, "FRONTEND_RENDER")
        self.assertGreaterEqual(causes[0].score, 80)
        ids = [c.cause_id for c in causes]
        self.assertIn("LONG_CONTEXT", ids)
        self.assertNotIn("SERVER_SLOW_OR_THROTTLED", ids)

    def test_tiny_chat_with_high_heap_points_to_extension_or_memory(self):
        browser = {
            "streaming_detected": True,
            "chars_per_sec": 3.0,
            "blocked_ratio": 0.42,
            "avg_fps": 18.0,
            "dom_nodes": 3200,
            "messages": 6,
            "js_heap_mb": 720,
            "tab_hidden_during_run": False,
        }
        causes = diagnose(net=_good_net(), browser=browser)
        self.assertEqual(causes[0].cause_id, "EXTENSION_OR_MEMORY")
        self.assertNotIn("FRONTEND_RENDER", [c.cause_id for c in causes])

    def test_steady_slow_points_to_server(self):
        causes = diagnose(net=_good_net(), browser=_load_json("browser_steady_slow.json"))
        self.assertEqual(causes[0].cause_id, "SERVER_SLOW_OR_THROTTLED")
        self.assertEqual(causes[0].score, 70)
        self.assertNotIn("FRONTEND_RENDER", [c.cause_id for c in causes])

    def test_bursty_and_stall_count_point_to_network(self):
        browser = dict(_load_json("browser_steady_slow.json"), max_gap_ms=6200, chars_per_event=85, chars_per_sec=6.0)
        causes = diagnose(net=_good_net(), browser=browser)
        self.assertEqual(causes[0].cause_id, "NETWORK")

        stalled = dict(_load_json("browser_steady_slow.json"), stall_count=4, max_gap_ms=2200, chars_per_event=10)
        stall_causes = diagnose(net=_good_net(), browser=stalled)
        self.assertIn("NETWORK", [c.cause_id for c in stall_causes])

    def test_collect_warnings_for_hidden_tab(self):
        warnings = collect_warnings({"tab_hidden_during_run": True, "streaming_detected": False})
        self.assertEqual(len(warnings), 2)

    def test_all_endpoints_down(self):
        net = [ProbeResult("chatgpt", "ChatGPT", "u", errors=["timed out"] * 3)]
        causes = diagnose(net=net)
        self.assertEqual(causes[0].cause_id, "NETWORK")
        self.assertEqual(causes[0].score, 90)

    def test_service_degradation(self):
        status = parse_summary(_load_json("status_degraded.json"))
        causes = diagnose(net=_good_net(), status=status)
        self.assertEqual([c.cause_id for c in causes], ["SERVICE_DEGRADED"])
        self.assertEqual(causes[0].score, 50)

    def test_no_evidence_returns_empty(self):
        self.assertEqual(diagnose(net=_good_net()), [])


class TestHandoffAndCli(unittest.TestCase):
    def test_build_handoff_keeps_recent_turns_and_clips(self):
        conv = _big_conversation(messages=20, chars_each=4000)
        text = build_handoff(conv, turns=2, max_chars=200)
        self.assertIn("# 续聊交接", text)
        self.assertEqual(text.count("我："), 2)
        self.assertEqual(text.count("ChatGPT："), 2)
        self.assertIn("中间省略", text)

    def test_script_subcommand_and_assets(self):
        for kind in ("probe", "lite", "userscript", "usercss"):
            self.assertGreater(len(load_script(kind)), 100)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["script", "probe"]), 0)
        self.assertIn("gpt-lag-doctor-probe", out.getvalue())

        out = io.StringIO()
        with mock.patch("gpt_lag_doctor.cli.write_clipboard") as mocked_copy, contextlib.redirect_stdout(out):
            self.assertEqual(main(["script", "lite", "--copy"]), 0)
        mocked_copy.assert_called_once()

        bm = build_bookmarklet("lite")
        self.assertTrue(bm.startswith("javascript:"))
        self.assertNotIn("\n", bm)
        self.assertNotIn("/*", bm)
        with self.assertRaises(ValueError):
            build_bookmarklet("probe")

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["script", "lite", "--bookmarklet"]), 0)
        self.assertTrue(out.getvalue().startswith("javascript:"))

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(main(["script", "probe", "--bookmarklet"]), 2)

    def test_compare_reports_and_cli(self):
        before = _load_json("browser_frontend.json")
        after = dict(before, chars_per_sec=18.5, max_gap_ms=400, blocked_ratio=0.05, avg_fps=58.0, tab_hidden_during_run=True)
        res = compare_reports(before, after)
        self.assertGreater(res["improved"], res["regressed"])
        self.assertEqual(len(res["warnings"]), 1)

        with tempfile.TemporaryDirectory() as tmp:
            bpath = Path(tmp) / "before.json"
            apath = Path(tmp) / "after.json"
            bpath.write_text(json.dumps(before), encoding="utf-8")
            apath.write_text(json.dumps(after), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["compare", str(bpath), str(apath), "--format", "json"])
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
            self.assertEqual(payload["improved"], res["improved"])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["compare", str(bpath), str(apath)]), 0)
            self.assertIn("[采样对比]", out.getvalue())

    def test_cli_clipboard_and_stdin_browser_report(self):
        report_text = (FIXTURES / "browser_frontend.json").read_text(encoding="utf-8")
        out = io.StringIO()
        with mock.patch("gpt_lag_doctor.cli.read_clipboard", return_value=report_text), contextlib.redirect_stdout(out):
            code = main(["--no-net", "--no-status", "--clipboard", "--format", "json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["causes"][0]["id"], "FRONTEND_RENDER")

        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(report_text)), contextlib.redirect_stdout(out):
            code = main(["--no-net", "--no-status", "--browser-report", "-", "--format", "json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["causes"][0]["id"], "FRONTEND_RENDER")

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(main(["--clipboard", "--browser-report", "-", "--no-net", "--no-status"]), 2)

    def test_cli_net_compare_proxies_json(self):
        fake = [{"proxy": "direct", "error": None, "result": ProbeResult("chatgpt", "direct", "u", samples_ms=[250.0], statuses=[403])}]
        out = io.StringIO()
        with mock.patch("gpt_lag_doctor.cli.compare_proxies", return_value=fake), contextlib.redirect_stdout(out):
            code = main(["net", "--proxy", "direct", "--format", "json"])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["mode"], "compare_proxies")
        self.assertEqual(payload["results"][0]["proxy"], "direct")

    def test_cli_context_handoff_and_offline_diagnose(self):
        export = str(FIXTURES / "conversations.json")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["context", export, "--format", "json"]), 0)
        ranking = json.loads(out.getvalue())
        self.assertEqual(len(ranking), 2)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["handoff", export, "--title", "周报"]), 0)
        self.assertIn("原对话：周报润色", out.getvalue())

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main([
                "--no-net",
                "--no-status",
                "--browser-report",
                str(FIXTURES / "browser_frontend.json"),
                "--format",
                "json",
            ])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["causes"][0]["id"], "FRONTEND_RENDER")

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(main(["handoff", export, "--pick", "9"]), 2)

    def test_v040_error_classification_tls_heuristic_download_and_compare_md(self):
        self.assertEqual(classify_net_error("The read operation timed out during _ssl.c handshake"), "tls_timeout")
        self.assertEqual(classify_net_error("timed out"), "timeout")
        self.assertEqual(classify_net_error("[Errno 11001] getaddrinfo failed"), "dns_error")
        self.assertEqual(classify_net_error("Connection reset by peer"), "connection_reset")
        self.assertEqual(classify_net_error("unexpected failure"), "other")

        tls_flaky = [
            ProbeResult(
                "chatgpt",
                "ChatGPT 网页入口",
                "https://chatgpt.com/",
                samples_ms=[310.0, 340.0],
                statuses=[200, 200],
                errors=["_ssl.c:983: The handshake operation timed out"] * 3,
            )
        ]
        self.assertEqual(tls_flaky[0].error_kinds, {"tls_timeout": 3})
        causes = diagnose(net=tls_flaky)
        self.assertEqual(causes[0].cause_id, "NETWORK")
        self.assertTrue(any("TLS 握手阶段超时" in ev for ev in causes[0].evidence))

        # Mocked download response
        class _FakeResp:
            def __init__(self):
                self._chunks = [b"a" * 100000, b"b" * 100000, b""]

            def read(self, n):
                return self._chunks.pop(0)

            def close(self):
                pass

        class _FakeOpener:
            def open(self, req, timeout):
                return _FakeResp()

        dl = measure_download(url="https://example.com/down", timeout=5.0, opener=_FakeOpener())
        self.assertIsNone(dl["error"])
        self.assertEqual(dl["bytes"], 200000)
        self.assertIsNotNone(dl["mbps"])

        # CLI compare --format markdown
        before = _load_json("browser_frontend.json")
        after = dict(before, chars_per_sec=19.0, max_gap_ms=300, blocked_ratio=0.04, avg_fps=60.0)
        md = format_compare_markdown(compare_reports(before, after))
        self.assertIn("| 指标 | 优化前 | 优化后 | 变化 | 结果 |", md)
        with tempfile.TemporaryDirectory() as tmp:
            bpath = Path(tmp) / "b.json"
            apath = Path(tmp) / "a.json"
            bpath.write_text(json.dumps(before), encoding="utf-8")
            apath.write_text(json.dumps(after), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["compare", str(bpath), str(apath), "--format", "markdown"])
            self.assertEqual(code, 0)
            self.assertIn("### gpt-lag-doctor 采样对比", out.getvalue())

        # CLI net --download JSON mode
        fake_dl = {"url": "u", "bytes": 2000000, "ttfb_ms": 200.0, "total_ms": 1000.0, "mbps": 16.0, "error": None, "error_kind": None}
        out = io.StringIO()
        with (
            mock.patch("gpt_lag_doctor.cli.run_net_check", return_value=tls_flaky),
            mock.patch("gpt_lag_doctor.cli.measure_download", return_value=fake_dl),
            contextlib.redirect_stdout(out),
        ):
            code = main(["net", "--download", "--format", "json"])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["download"]["mbps"], 16.0)
        self.assertEqual(payload["results"][0]["error_kinds"], {"tls_timeout": 3})

    def test_v050_diagnose_markdown_and_probe_burst_fix(self):
        probe_src = load_script("probe")
        self.assertIn("charsAdded - growth[0].delta", probe_src)
        self.assertIn("version: '0.5.0'", probe_src)
        self.assertIn("v0.5.0", load_script("lite"))

        browser = _load_json("browser_frontend.json")
        md = format_diagnose_markdown(
            version="0.5.0",
            causes=diagnose(net=_good_net(), browser=browser),
            net=_good_net(),
            browser=browser,
            warnings=["测试提示"],
        )
        self.assertIn("### gpt-lag-doctor 0.5.0 诊断报告", md)
        self.assertIn("| 排名 | 可能原因 | 把握度 | 主要依据 |", md)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main([
                "--no-net",
                "--no-status",
                "--browser-report",
                str(FIXTURES / "browser_frontend.json"),
                "--format",
                "markdown",
            ])
        self.assertEqual(code, 0)
        self.assertIn("> 注意：测试提示", md)
        self.assertIn("### gpt-lag-doctor 0.5.0 诊断报告", out.getvalue())
        self.assertIn("浏览器前端渲染卡顿", out.getvalue())


if __name__ == "__main__":
    unittest.main()
