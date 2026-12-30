# gpt-lag-doctor

[![CI](https://github.com/wanght0921/gpt-lag-doctor/actions/workflows/ci.yml/badge.svg)](https://github.com/wanght0921/gpt-lag-doctor/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/wanght0921/gpt-lag-doctor)](https://github.com/wanght0921/gpt-lag-doctor/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-3776AB.svg)](pyproject.toml)

简体中文 | [English](README_EN.md)

诊断网页端 ChatGPT 出字变慢（如一秒一个字、输入卡顿、半天蹦出一整段）的零依赖排查工具，仅使用 Python 3.8+ 标准库，配套只读采样脚本与长对话渲染缓解脚本/用户样式。

## 为什么会慢成“一秒一个字”？

网上常把原因笼统一句归结为“Token 消耗太高”，但实际体验里“很慢”通常来自 6 种不同瓶颈，对应做法也不同：

| 现象特征 | 最可能原因 | 有效做法 | 无效做法 |
| --- | --- | --- | --- |
| 滚动页面、打字一起卡，风扇狂转，新开对话立刻恢复 | **浏览器前端渲染卡顿**：长对话把几百轮 DOM 全部堆在页面里，每蹦一个字整页重排 | 用 `handoff` 切新对话，或开启 `lite-mode` | 换代理节点、换模型 |
| 对话只有几条消息，但主线程卡死或标签页内存飙高 | **浏览器扩展干扰或内存泄漏** | 无痕窗口复测，排查翻译/Grammarly 类扩展 | 换节点、切新对话 |
| 单个对话聊了上百轮，新对话很快但旧对话越来越慢 | **单对话上下文过长**：每次回复服务端都要重新处理整段历史上下文 | 用 `context` 查体量，用 `handoff` 生成交接摘要后开新对话 | 换代理节点 |
| 浏览器不卡，但文字停顿数秒后成块刷出 | **网络抖动或代理缓冲**：链路高延迟/丢包，或代理缓存了 SSE 流式响应 | 用 `net --proxy` 对比并切换节点，或关闭代理流式缓冲 | 开新对话、换模型 |
| 浏览器完全空闲，网络延迟正常，但文字匀速一秒一两个字 | **服务端出字慢 / 限速 / 负载高**：高强度使用触发账号限流、被切到慢档或重推理模型 | 切换更轻的模型，或等额度窗口恢复；有 API Key 可用 `bench` 实测 | 换网络节点（限速按账号计） |
| 新旧对话都很慢，且官网状态页显示降级 | **OpenAI 服务端降级或故障** | 查 `status.openai.com`，等官方修复或临时换模型 | 折腾本机浏览器 |

## 快速开始

### 1. 安装或直接运行

```bash
pip install git+https://github.com/wanght0921/gpt-lag-doctor.git
gpt-lag-doctor diagnose
```

无需安装任何依赖，也可以克隆仓库后直接运行：

```bash
python -m gpt_lag_doctor diagnose
```

### 2. 在变慢的网页里采样（免手动存文件）

1. 把只读采样脚本直接复制到剪贴板：

```bash
gpt-lag-doctor script probe --copy
```

2. 在 `chatgpt.com` 打开变慢的对话，按 `F12` 切到 `Console`，粘贴回车（Chrome 首次粘贴可能需要先输入 `allow pasting` 回车），20 秒内发一条消息让它开始输出并保持标签页在前台。
3. 脚本结束后会自动把 JSON 报告复制到剪贴板（零网络请求、不读聊天正文），回到终端直接联合诊断：

```bash
gpt-lag-doctor diagnose --clipboard
```

也支持保存为文件后用 `--browser-report report.json`，或通过管道用 `--browser-report -` 传入。

### 3. 长对话渲染提速（临时 / 长期）

按使用习惯任选一种方式开启：

- 临时提速（刷新还原）：运行 `gpt-lag-doctor script lite --copy`，粘贴到 `chatgpt.com` 的 Console 回车（或直接复制 [browser/lite-mode.js](browser/lite-mode.js)），再次运行即可关闭。
- 书签栏一键开关：运行 `gpt-lag-doctor script lite --bookmarklet --copy`，把复制出的 `javascript:` 链接存为浏览器书签，之后点一下书签就能开关提速，不用开 F12。
- 长期生效：把 [browser/chatgpt-lite-mode.user.js](browser/chatgpt-lite-mode.user.js) 装进 Tampermonkey / Violentmonkey，或把 [browser/lite-mode.user.css](browser/lite-mode.user.css) 导入 Stylus。

原理都是给每轮对话注入 CSS `content-visibility: auto`，让浏览器跳过屏幕外旧消息的排版和绘制，消息内容不删除，`Ctrl+F` 照常搜索。

### 4. 多代理节点延迟与抖动对比

如果你在本地代理软件里开了多个 HTTP 端口，可以直接对比它们访问 `chatgpt.com` 的中位延迟、p90、抖动和失败率：

```bash
gpt-lag-doctor net --proxy direct --proxy http://127.0.0.1:7890 --proxy http://127.0.0.1:7891

# 附带 2 MB Cloudflare 下载测速，识别“握手慢但带宽高”的中转链路
gpt-lag-doctor net --download
```

注：标准库仅直接支持 `http://` / `https://` 代理端口（SOCKS 节点请填写代理软件提供的本地 HTTP 端口）。

### 5. 分析对话导出（直接读 `.zip` / `.json` / `.txt`）

在 ChatGPT 设置中导出的原始 `.zip` 压缩包无需手动解压，可直接交给 `context` 和 `handoff` 分析（内存只读，不解压到磁盘）：

```bash
# 按估算 tokens 排序，列出最重的对话
gpt-lag-doctor context chatgpt-export.zip

# 为最长的第 1 个对话生成续聊交接文件
gpt-lag-doctor handoff chatgpt-export.zip --pick 1 -o handoff.md
```

### 6. 对比优化前后两份采样报告

切换节点、开启 `lite-mode` 或新开对话后，再跑一次 `probe.js`，可直接对比各项指标有没有真变快：

```bash
gpt-lag-doctor compare before.json after.json
gpt-lag-doctor compare before.json after.json --format markdown
```

### 7. 对比模型出字速度（可选，需自有 API Key）

```bash
# PowerShell
$env:OPENAI_API_KEY="sk-..."
gpt-lag-doctor bench --model gpt-4o-mini --model gpt-4o
```

## 常用子命令

| 命令 | 作用 |
| --- | --- |
| `diagnose` | 综合网络、OpenAI 状态页、浏览器采样（支持 `--clipboard` / `-`）与对话导出，输出按把握度排序的原因和建议 |
| `net` | 测量当前网络延迟、抖动与错误分类（含 TLS 握手超时）；加 `--proxy` 可对比节点，加 `--download` 可附带 2 MB 下载测速 |
| `status` | 读取 OpenAI 官方公开状态页并筛选 ChatGPT 相关异常组件和进行中事件 |
| `script <name>` | 输出或 `--copy` 复制内置浏览器脚本（`probe`、`lite`、`userscript`、`usercss`）；`lite` 支持 `--bookmarklet` |
| `compare <before> <after>` | 对比优化前后的两份 `probe.js` 报告（支持 `--format json` 和 `markdown`），直观看出各项指标变化 |
| `context <file>` | 直接解析 `.zip`、`conversations.json` 或纯文本对话，按估算 tokens 排序标注“正常 / 偏重 / 过重” |
| `handoff <file>` | 生成“旧对话总结提示词 + 最近几轮原文”的新对话交接文档 |
| `bench --model <name>` | 使用自有 API Key 流式测速，输出首字延迟与 tokens/秒 |

所有诊断类命令均支持 `--format json`，`diagnose` 与 `compare` 另外支持 `--format markdown`。

## 运行测试与参与贡献

```bash
python -m unittest discover -s tests -v
```

变更历史见 [CHANGELOG.md](CHANGELOG.md)，参与维护与反馈 DOM 选择器变更见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 开源协议

基于 [MIT License](LICENSE) 开源。
