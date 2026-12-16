# gpt-lag-doctor

[![CI](https://github.com/wanght0921/gpt-lag-doctor/actions/workflows/ci.yml/badge.svg)](https://github.com/wanght0921/gpt-lag-doctor/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/wanght0921/gpt-lag-doctor)](https://github.com/wanght0921/gpt-lag-doctor/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-3776AB.svg)](pyproject.toml)

[简体中文](README.md) | English

A zero-dependency Python 3.8+ diagnostic CLI and two lightweight browser console scripts to pinpoint why ChatGPT web output slows down to a crawl—and tell you whether to start a fresh chat, enable DOM lite-mode, switch models, switch network routes, or wait for OpenAI / rate-limit recovery.

## Why "1 Char Per Second" Happens

Slow streaming usually comes from one of 5 distinct bottlenecks:

| Symptom | Likely Cause | What Works | What Doesn't |
| --- | --- | --- | --- |
| Typing and scrolling lag too; fresh chat is instant | **Browser DOM reflow lag** (hundreds of turns mounted at once) | Run `handoff` to start fresh, or run `browser/lite-mode.js` | Switching proxy or model |
| Old thread gets slower while a new chat is fast | **Oversized conversation context** | Inspect with `context`, roll over with `handoff` | Switching proxy |
| Browser is idle; text stalls 3–10s then arrives in chunks | **Network jitter or proxy SSE buffering** | Switch to a stable route or disable proxy buffering | New chat or model |
| Browser is idle; network is fast; text trickles steadily | **Server-side slowness, heavy reasoning model, or account throttling** | Switch to a lighter model or wait for the quota window; test with `bench` | Switching proxy (limits are per account) |
| Both new and old chats are slow and status page shows degradation | **OpenAI service degradation** | Check `status.openai.com` and wait or switch models | Tweaking browser settings |

## Quick Start

```bash
pip install git+https://github.com/wanght0921/gpt-lag-doctor.git
gpt-lag-doctor diagnose
```

Or run directly from a clone with zero dependencies:

```bash
python -m gpt_lag_doctor diagnose
```

### Combine With Browser Sampling

1. Open the slow thread on `chatgpt.com`, press `F12`, and switch to `Console`.
2. Paste [browser/probe.js](browser/probe.js) and trigger a ChatGPT reply within 20 seconds while keeping the tab visible. It is read-only and makes no network requests.
3. Save the copied JSON as `report.json` and run:

```bash
gpt-lag-doctor diagnose --browser-report report.json
```

### Mitigate Long-Thread Browser Lag

- Temporary in-page relief (non-destructive, reverts on refresh): paste [browser/lite-mode.js](browser/lite-mode.js) into Console to inject CSS `content-visibility: auto` on conversation turns.
- Clean fresh-chat rollover from exported `conversations.json` (or copied `.txt`):

```bash
gpt-lag-doctor context conversations.json
gpt-lag-doctor handoff conversations.json --pick 1 -o handoff.md
```

### Compare Model Speed via Official API (Optional)

```bash
export OPENAI_API_KEY="sk-..."
gpt-lag-doctor bench --model gpt-4o-mini --model gpt-4o
```

## Subcommands

| Command | Purpose |
| --- | --- |
| `diagnose` | Combine network latency, OpenAI status page, browser probe, and chat export into ranked causes and actions |
| `net` | Measure median/p90 latency, jitter, and failure rate to `chatgpt.com`, `api.openai.com`, and `status.openai.com` |
| `status` | Query the public OpenAI status page for degraded ChatGPT components and active incidents |
| `context <file>` | Estimate token size and rank oversized chats in `conversations.json` or plain text |
| `handoff <file>` | Generate a fresh-chat handoff prompt with recent turns |
| `bench --model <name>` | Benchmark streaming TTFT and tokens/sec with your own `OPENAI_API_KEY` |

## Tests & License

```bash
python -m unittest discover -s tests -v
```

Released under the [MIT License](LICENSE).
