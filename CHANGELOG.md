# 更新日志 (Changelog)

本文档记录 `gpt-lag-doctor` 的版本变更。

## [v0.1.0] - 2026-12-16

### 新增
- 发布零第三方依赖诊断工具 `gpt-lag-doctor`（仅使用 Python 3.8+ 标准库），包含 `diagnose`、`net`、`status`、`context`、`handoff`、`bench` 六个子命令。
- 配套两段浏览器控制台脚本：[browser/probe.js](browser/probe.js)（20 秒只读采样帧率、长任务阻塞、DOM 节点与出字节奏）与 [browser/lite-mode.js](browser/lite-mode.js)（注入 `content-visibility: auto` 临时缓解长对话渲染卡顿）。
- 规则诊断引擎自动区分浏览器前端卡顿、单对话上下文过长、网络抖动/代理缓冲、OpenAI 服务降级与服务端出字慢/限速，并给出对应建议。
- 提供 `pyproject.toml` 打包配置、16 项单元测试、GitHub Actions CI、中英文 README 与 MIT 许可证。
