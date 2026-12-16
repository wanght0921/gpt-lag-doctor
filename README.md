# gpt-lag-doctor

[![CI](https://github.com/wanght0921/gpt-lag-doctor/actions/workflows/ci.yml/badge.svg)](https://github.com/wanght0921/gpt-lag-doctor/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/wanght0921/gpt-lag-doctor)](https://github.com/wanght0921/gpt-lag-doctor/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-3776AB.svg)](pyproject.toml)

简体中文 | [English](README_EN.md)

诊断网页端 ChatGPT 出字变慢（如一秒一个字、输入卡顿、半天蹦出一整段）的零依赖排查工具，仅使用 Python 3.8+ 标准库，配套两段只读/可逆的浏览器控制台脚本。

## 为什么会慢成“一秒一个字”？

网上常把原因笼统一句归结为“Token 消耗太高”，但实际体验里“很慢”通常来自 5 种完全不同的瓶颈，对应做法也不同：

| 现象特征 | 最可能原因 | 有效做法 | 无效做法 |
| --- | --- | --- | --- |
| 滚动页面、打字一起卡，风扇狂转，新开对话立刻恢复 | **浏览器前端渲染卡顿**：长对话把几百轮 DOM 全部堆在页面里，每蹦一个字整页重排 | 用 `handoff` 切新对话，或运行 `browser/lite-mode.js` | 换代理节点、换模型 |
| 单个对话聊了上百轮，新对话很快但旧对话越来越慢 | **单对话上下文过长**：每次回复服务端都要重新处理整段历史上下文 | 用 `context` 查体量，用 `handoff` 整理交接摘要后开新对话 | 换代理节点 |
| 浏览器不卡，但文字停顿 3–10 秒后突然整块刷出 | **网络抖动或代理缓冲**：链路高延迟/丢包，或代理缓存了 SSE 流式响应 | 换稳定网络或关闭代理的流式缓冲 | 开新对话、换模型 |
| 浏览器完全空闲，网络延迟正常，但文字匀速一秒一两个字 | **服务端出字慢 / 限速 / 负载高**：高强度使用触发账号限流、被切到慢档或重推理模型 | 切换更轻的模型，或等额度窗口恢复；有 API Key 可用 `bench` 实测 | 换网络节点（限速按账号计） |
| 新旧对话都很慢，且官网状态页显示降级 | **OpenAI 服务端降级或故障** | 查 `status.openai.com`，等官方修复或临时换模型 | 折腾本机浏览器 |

## 快速开始

### 1. 运行本机一键诊断（网络 + OpenAI 状态页）

无需安装任何依赖，直接执行：

```bash
python -m gpt_lag_doctor diagnose
```

也可以安装为全局命令：

```bash
pip install git+https://github.com/wanght0921/gpt-lag-doctor.git
gpt-lag-doctor diagnose
```

### 2. 在变慢的网页里采样（区分浏览器卡顿 vs 服务端慢）

1. 在 `chatgpt.com` 打开变慢的那个对话，按 `F12` 打开开发者工具，切到 `Console`。
2. 复制 [browser/probe.js](browser/probe.js) 粘贴回车（Chrome 首次粘贴可能需要先输入 `allow pasting` 回车）。
3. 在 20 秒内向 ChatGPT 发送一条消息让它开始输出，保持该标签页在前台。
4. 脚本只读取页面指标（帧率、主线程长任务阻塞比、DOM 节点数、出字节奏），不修改页面、不发网络请求；结束后把复制出来的 JSON 保存为 `report.json`，再联合诊断：

```bash
python -m gpt_lag_doctor diagnose --browser-report report.json
```

### 3. 长对话临时提速（不删消息）

如果诊断指向“浏览器前端渲染卡顿”，又暂时不想切新对话，可以把 [browser/lite-mode.js](browser/lite-mode.js) 粘贴到页面控制台运行。脚本仅添加 CSS `content-visibility: auto`，让浏览器跳过屏幕外旧消息的排版与绘制，消息仍可滚动查看和 `Ctrl+F` 搜索，再运行一次即可关闭，刷新页面自动还原。

### 4. 分析对话体量并生成新对话交接包

在 ChatGPT 设置中导出数据得到 `conversations.json`（或直接全选复制对话存成 `.txt`），找出过重的对话并生成交接模板：

```bash
# 按估算 tokens 排序，列出最重的对话
python -m gpt_lag_doctor context conversations.json

# 为最长的第 1 个对话生成续聊交接文件
python -m gpt_lag_doctor handoff conversations.json --pick 1 -o handoff.md
```

### 5. 对比模型出字速度（可选，需自有 API Key）

如果你有自己的 OpenAI API Key，可以用 `bench` 实测不同模型的首字延迟（TTFT）与每秒 tokens，辅助判断该切哪个模型：

```bash
# PowerShell
$env:OPENAI_API_KEY="sk-..."
python -m gpt_lag_doctor bench --model gpt-4o-mini --model gpt-4o
```

## 常用子命令

| 命令 | 作用 |
| --- | --- |
| `diagnose` | 综合网络、OpenAI 状态页、浏览器采样与对话导出，输出按把握度排序的原因和建议 |
| `net` | 多次测量 `chatgpt.com`、`api.openai.com`、`status.openai.com` 的中位延迟、p90、抖动与失败率 |
| `status` | 读取 OpenAI 官方公开状态页并筛选 ChatGPT 相关异常组件和进行中事件 |
| `context <file>` | 解析 `conversations.json` 或纯文本对话，按估算 tokens 排序标注“正常 / 偏重 / 过重” |
| `handoff <file>` | 生成“旧对话总结提示词 + 最近几轮原文”的新对话交接文档 |
| `bench --model <name>` | 使用自有 API Key 流式测速，输出首字延迟与 tokens/秒 |

所有诊断类命令均支持 `--format json` 输出结构化结果。

## 运行测试

```bash
python -m unittest discover -s tests -v
```

## 开源协议

基于 [MIT License](LICENSE) 开源。
