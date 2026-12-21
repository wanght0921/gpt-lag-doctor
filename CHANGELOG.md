# 更新日志 (Changelog)

本文档记录 `gpt-lag-doctor` 的版本变更。

## [v0.2.0] - 2026-12-21

### 修复
- 修复 [browser/probe.js](browser/probe.js) 在标签页切到后台（`tab_hidden_during_run=true`）时仍误判为“前端渲染卡顿”的问题；`diagnose` 现在也会在文本和 JSON 输出中显式提示后台降频告警。
- [browser/lite-mode.js](browser/lite-mode.js) 同时兼容 `article` 与 `div` 两种 `data-testid^="conversation-turn-"` 容器节点，并在控制台补充消息条数提示。

### 新增
- 新增 `net --proxy`（可重复传入，支持 `direct`、`default` 与 `http://` / `https://` 代理地址）多节点对比模式，按失败率、中位延迟与抖动排序推荐，并对带密码的代理地址做脱敏展示；传入 `socks*://` 时给出明确提示。
- 新增 `script {probe,lite,userscript,usercss} [--copy]` 子命令，并将 `browser/` 下 4 份脚本打包进 wheel，安装后无需克隆仓库即可直接调用或复制到剪贴板。
- 新增 `diagnose --clipboard` 与 `--browser-report -`（标准输入），免去手动保存 `report.json` 的步骤。
- `context`、`handoff` 与 `diagnose --export` 支持直接读取 ChatGPT 导出的 `.zip` 压缩包（内存只读解析其中的 `conversations.json`，不解压到磁盘）。
- 新增持久提速方案：[browser/chatgpt-lite-mode.user.js](browser/chatgpt-lite-mode.user.js)（Tampermonkey / Violentmonkey 油猴脚本）与 [browser/lite-mode.user.css](browser/lite-mode.user.css)（Stylus 用户样式）。
- `diagnose` 新增 `EXTENSION_OR_MEMORY` 判定，区分“消息很少但内存/主线程阻塞高（扩展干扰或泄漏）”与“长对话 DOM 卡顿”；`probe.js` 补充 `stall_count`、`p95_gap_ms`、`max_delta` 和 `first_growth_ms` 指标。
- 新增 [CONTRIBUTING.md](CONTRIBUTING.md) 与 GitHub Issue / PR 模板。

## [v0.1.0] - 2026-12-16

### 新增
- 发布零第三方依赖诊断工具 `gpt-lag-doctor`（仅使用 Python 3.8+ 标准库），包含 `diagnose`、`net`、`status`、`context`、`handoff`、`bench` 六个子命令。
- 配套两段浏览器控制台脚本：[browser/probe.js](browser/probe.js)（20 秒只读采样帧率、长任务阻塞、DOM 节点与出字节奏）与 [browser/lite-mode.js](browser/lite-mode.js)（注入 `content-visibility: auto` 临时缓解长对话渲染卡顿）。
- 规则诊断引擎自动区分浏览器前端卡顿、单对话上下文过长、网络抖动/代理缓冲、OpenAI 服务降级与服务端出字慢/限速，并给出对应建议。
- 提供 `pyproject.toml` 打包配置、16 项单元测试、GitHub Actions CI、中英文 README 与 MIT 许可证。
