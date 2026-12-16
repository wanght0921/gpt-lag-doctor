import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from gpt_lag_doctor.bench import BenchResult, consume_stream, iter_sse_events
from gpt_lag_doctor.cli import main
from gpt_lag_doctor.conversations import (
    Conversation,
    Message,
    assess_level,
    load_export,
    load_plain_text,
    rank_conversations,
)
from gpt_lag_doctor.diagnose import diagnose
from gpt_lag_doctor.handoff import build_handoff
from gpt_lag_doctor.net import ProbeResult, describe_proxies, run_net_check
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

    def test_describe_proxies_strips_credentials(self):
        proxies = describe_proxies(lambda: {"https": "http://user:secret@127.0.0.1:7890", "no": "localhost"})
        self.assertEqual(proxies, {"https": "http://127.0.0.1:7890"})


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

    def test_steady_slow_points_to_server(self):
        causes = diagnose(net=_good_net(), browser=_load_json("browser_steady_slow.json"))
        self.assertEqual(causes[0].cause_id, "SERVER_SLOW_OR_THROTTLED")
        self.assertEqual(causes[0].score, 70)
        self.assertNotIn("FRONTEND_RENDER", [c.cause_id for c in causes])

    def test_bursty_delivery_points_to_network(self):
        browser = dict(_load_json("browser_steady_slow.json"), max_gap_ms=6200, chars_per_event=85, chars_per_sec=6.0)
        causes = diagnose(net=_good_net(), browser=browser)
        self.assertEqual(causes[0].cause_id, "NETWORK")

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


if __name__ == "__main__":
    unittest.main()
