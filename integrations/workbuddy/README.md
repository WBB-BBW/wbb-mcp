# WorkBuddy固定安装与配置

从 GitHub Release 下载 `WBB_MCP_0.12.6_WorkBuddy_macOS.zip` 并解压，在终端执行：

```sh
sh "/解压目录/WBB_MCP_0.12.6_WorkBuddy_macOS/install.command"
```

安装后按输出的路径，将生成的 `workbuddy-mcp.json` 中 WBB 项加入已有配置；或使用下方 configure 命令。安装阶段需要联网和 uv 或 Python 3.11 以上。默认运行目录是 `~/Library/Application Support/WBB/runtimes/0.12.6-workbuddy.1`。

也可按根README从源码启动。维护者需要生成固定发布环境时：先`uv build`，将wheel、锁定的requirements.txt、setup.py、verify_connection.py、install.command和expected-runtime.json放在同一分发目录，生成bundle-manifest.json后运行安装脚本。仓库维护者可使用scripts/package_workbuddy.py从已验证固定安装构建该包；不要直接使用不存在的分发清单。

`python3 /解压目录/WBB_MCP_0.12.6_WorkBuddy_macOS/setup.py configure --launcher "$HOME/Library/Application Support/WBB/runtimes/0.12.6-workbuddy.1/run_mcp.sh"`仅合并用户级`~/.workbuddy/mcp.json`的WBB项，先做本地私有备份，保留其他MCP和自定义环境变量。可指定--workspace、--delivery、--context和--config。默认工作目录在用户Library/Application Support/WBB，交付目录在Desktop/WBB。

configure返回receipt；`setup.py restore /absolute/receipt.json`仅恢复WBB项，保留其他MCP的后续更改。如果WBB本身被再次修改，回退会拒绝覆盖。

verify_connection.py建立独立新stdio连接，核对预期版本、build_id、工具契约以及资源/提示词；不启动Adobe，不代表WorkBuddy已有聊天已重连。expected-runtime.json应来自当前实际构建，不能沿用另一版本的哈希。

配置字段依据：[WorkBuddy MCP说明](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/MCP-Guide)；timeout为毫秒连接超时，不保证长时间原生渲染的等待期限。超时后查任务，勿重复原生执行。
