# 开发说明（Claude 与 Codex 共用）

先读 `docs/PROGRESS.md`。用中文与用户交流。每次改动后更新该文件的状态和日志。

## 结构

- `mailhub/core.py`：全部业务规则。发送状态 `claimed → sending → accepted / rejected / unknown`。
- `mailhub/store.py`：共享 SQLite，位于 `~/.mailhub`。不要放到 AppData，打包版客户端可能各有一份重定向副本。
- `mailhub/files.py`：开放目录检查、搜索、附件副本。`mailhub/mime.py`：生成与解析邮件。
- `mailhub/providers/`：`imap_smtp`（JAIST、QQ、Gmail 应用密码）、`outlook_app`（经典版 Outlook，COM 对象只能在它的专用线程中使用）、`graph`（Outlook OAuth）、`gmail`、`demo`（模拟）。
- `mailhub/features.py`：联系人、整理、摘要、定时、设置。`mailhub/extract.py`：提取和识别文字。`mailhub/background.py`：计划任务、通知、登录窗口。
- `mailhub/i18n.py`、`mailhub/translations.py`：界面语言。代码里写中文原文并用 `tr("…{0}…", 值)` 包住，再在 `translations.py` 补上英语和日语，`tests/test_i18n.py` 会检查遗漏。用户可见的文档改动要同步三种语言的 README 和 ACCOUNTS。
- `mailhub/server.py`：MCP 工具。`mailhub/cli.py`：用户命令和向导。`mailhub/clients.py`：客户端配置。

## 不能破坏的规则

- 提交给服务器之后的任何意外都记为 `unknown`，不能记为 `rejected`，也不能自动重发。
- 提交和同步草稿时必须持有该草稿的文件锁。
- 只删除或替换 Message-ID 以 `mailhub.` 开头的草稿；IMAP 上只用 `UID EXPUNGE`。
- 本仓库是公开的。错误信息、日志、测试、文档和提交说明中不得出现凭据、邮件内容、真实姓名或真实邮箱地址。
- 不要让用户在聊天中提供密码。登录只通过 `setup.cmd` 或 `mailhub login`。
- 每个新功能都要有对应的 MCP 工具，并加进 `test_every_tool_can_be_called_by_the_ai`。
- 真实发信只在用户明确授权后，发到用户指定的地址。测试一律用 `demo` 或测试服务器。
- 不要动用户 Outlook 中已有的未发草稿。

## 测试

命令见 `docs/TEST_REPORT.md`。改动 `core.py` 或适配器后要跑全部测试，包括 WSL 中的 IMAP 测试。
