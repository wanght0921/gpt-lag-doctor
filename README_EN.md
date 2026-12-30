# gpt-lag-doctor

[![CI](https://github.com/wanght0921/gpt-lag-doctor/actions/workflows/ci.yml/badge.svg)](https://github.com/wanght0921/gpt-lag-doctor/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/wanght0921/gpt-lag-doctor)](https://github.com/wanght0921/gpt-lag-doctor/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-3776AB.svg)](pyproject.toml)

[简体中文](README.md) | English

A zero-dependency Python 3.8+ diagnostic CLI, read-only browser probe, and persistent CSS lite-mode helpers to pinpoint why ChatGPT web output slows down—and tell you whether to start a fresh chat, disable a conflicting extension, enable DOM lite-mode, switch proxy routes, switch models, or wait for OpenAI / rate-limit recovery.

## Why "1 Char Per Second" Happens

Slow streaming usually comes from one of 6 distinct bottlenecks:

| Symptom | Likely Cause | What Works | What Doesn't |
| --- | --- | --- | --- |
| Typing and scrolling lag too; fresh chat is instant | **Browser DOM reflow lag** (hundreds of turns mounted at once) | Run `handoff` to start fresh, or enable `lite-mode` | Switching proxy or model |
| Few messages, yet main thread stalls or JS heap spikes | **Extension conflict or tab memory leak** | Retest in Incognito without extensions | Switching proxy or starting a new chat |
| Old thread gets slower while a new chat is fast | **Oversized conversation context** | Inspect with `context`, roll over with `handoff` | Switching proxy |
| Browser is idle; text stalls for seconds then arrives in chunks | **Network jitter or proxy SSE buffering** | Compare routes via `net --proxy`, or disable proxy buffering | New chat or model |
| Browser is idle; network is fast; text trickles steadily | **Server-side slowness, heavy reasoning model, or account throttling** | Switch to a lighter model or wait for the quota window; test with `bench` | Switching proxy (limits are per account) |
| Both new and old chats are slow and status page shows degradation | **OpenAI service degradation** | Check `status.openai.com` and wait or switch models | Tweaking browser settings |

## Quick Start

```bash
pip install git+https://github.com/wanght0921/gpt-lag-doctor.git
gpt-lag-doctor diagnose
```

### Browser Sampling (No Manual File Saving)

```bash
# 1. Copy the read-only probe script to your clipboard
gpt-lag-doctor script probe --copy

# 2. On chatgpt.com, open DevTools Console, paste, run, and trigger a reply within 20s.
# 3. Analyze the JSON copied back to your clipboard:
gpt-lag-doctor diagnose --clipboard
```

You can also pass `--browser-report report.json` or `--browser-report -` (stdin).

### Long-Thread DOM Relief (Temporary or Persistent)

- **One-off console toggle**: `gpt-lag-doctor script lite --copy` (or [browser/lite-mode.js](browser/lite-mode.js)).
- **Bookmarks-bar toggle**: `gpt-lag-doctor script lite --bookmarklet --copy` to generate a single-line `javascript:` bookmarklet.
- **Persistent userscript**: install [browser/chatgpt-lite-mode.user.js](browser/chatgpt-lite-mode.user.js) in Tampermonkey / Violentmonkey.
- **Persistent Stylus usercss**: import [browser/lite-mode.user.css](browser/lite-mode.user.css).

All three inject CSS `content-visibility: auto` on conversation turns with zero network requests and keep `Ctrl+F` working.

### Compare Candidate Proxy Routes

```bash
gpt-lag-doctor net --proxy direct --proxy http://127.0.0.1:7890 --proxy http://127.0.0.1:7891

# Include an optional 2 MB Cloudflare download check to spot slow-TLS / fast-bandwidth relays
gpt-lag-doctor net --download
```

Routes are ranked by failure rate, median TTFB, and jitter with credentials stripped from output.

### Analyze ChatGPT `.zip` Exports Directly

```bash
gpt-lag-doctor context chatgpt-export.zip
gpt-lag-doctor handoff chatgpt-export.zip --pick 1 -o handoff.md
```

### Verify Before vs. After Any Fix

```bash
gpt-lag-doctor compare before.json after.json
gpt-lag-doctor compare before.json after.json --format markdown
```

### Compare Model Speed via Official API (Optional)

```bash
export OPENAI_API_KEY="sk-..."
gpt-lag-doctor bench --model gpt-4o-mini --model gpt-4o
```

## Subcommands

| Command | Purpose |
| --- | --- |
| `diagnose` | Combine network latency, OpenAI status, browser probe (`--clipboard` / `-`), and chat export (`--format text`, `json`, or `markdown`) |
| `net` | Measure latency, jitter, and error classes (including TLS handshake timeouts); add `--proxy` to compare routes and `--download` for a 2 MB speed check |
| `status` | Query the public OpenAI status page for degraded ChatGPT components and active incidents |
| `script <name>` | Print or `--copy` bundled helpers (`probe`, `lite`, `userscript`, `usercss`); supports `--bookmarklet` for `lite` |
| `compare <before> <after>` | Compare two `probe.js` reports (`--format json` or `markdown`) to verify whether a fix improved speed and reduced stalls/DOM load |
| `context <file>` | Parse `.zip`, `conversations.json`, or plain text and rank oversized threads |
| `handoff <file>` | Generate a fresh-chat handoff prompt with recent turns |
| `bench --model <name>` | Benchmark streaming TTFT and tokens/sec with your own `OPENAI_API_KEY` |

## Tests, Changelog & License

```bash
python -m unittest discover -s tests -v
```

See [CHANGELOG.md](CHANGELOG.md), [CONTRIBUTING.md](CONTRIBUTING.md), and [LICENSE](LICENSE) (MIT).
