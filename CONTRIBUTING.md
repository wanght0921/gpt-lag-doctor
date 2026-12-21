# 贡献指南 (Contributing)

欢迎提交缺陷修复、诊断规则优化和浏览器兼容性改进。核心 Python 包保持零第三方依赖（仅使用 Python 3.8+ 标准库）。

## 本地开发与测试

1. 运行单元测试：

```bash
python -m unittest discover -s tests -v
```

2. 校验浏览器脚本是否正常打包（避免 `pip install` 后找不到脚本）：

```bash
python -m pip install .
gpt-lag-doctor script probe > /dev/null
```

## 提交 Issue 与 Pull Request

- 提交 Bug 或页面结构变更导致的脚本失效时，请附带 `probe.js` 的脱敏 JSON（删除个人内容前本身只含数值指标）和浏览器版本。
- 修改 `diagnose.py` 的判定阈值时，请在 [tests/test_doctor.py](tests/test_doctor.py) 补充对应的正反样本。
- 更新 `browser/*.js` 后请确保只读或可逆、零外部请求，不读取或上传用户的聊天正文。
