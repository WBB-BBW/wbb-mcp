# 贡献与测试

```sh
uv sync --frozen --python 3.12
uv run pytest -q
uv run ruff check src tests scripts integrations --exclude skill_data --select F
uv build
```

普通测试不启动Adobe。真实原生测试需在macOS安装对应Adobe软件并明确使用自己的夹具，例如`uv run python scripts/smoke_curve_union.py /absolute/new-fixture-dir`。运行前阅读脚本，目录必须是新目录；不要用客户文件做夹具，不删除不确定标记或强退Adobe。当前仓库未配置自动CI；普通测试结果以实际运行记录为准。

修改流程：输入契约在models.py及vector_models.py；MCP资源/工具在server.py；渲染固定模板在photoshop.py和illustrator.py；任务、哈希与验收在runtime.py及对应模块。新增功能需写清输入、拒绝条件、输出证据，并补与风险相称的测试。视觉质量、结构检查和原生执行分别报告。

PR说明具体触发条件、最终行为及实际验证。不要提交素材、客户输出、环境配置或凭证。示例使用测试生成图形或明确可再分发的素材。
