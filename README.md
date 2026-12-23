# MailHub

在一台 Windows 电脑上，让 Claude 和 Codex 用中文指令共同管理多个邮箱：搜索、阅读、找本地附件、写草稿、按明确指令发送。

两个客户端各自启动一个本地 MCP 进程，共用 `C:\Users\<用户>\.mailhub` 中的账号配置、草稿、版本号、发送记录和锁。没有公网端口，也不需要服务器。

## 安装和更新

需要 Windows 和 Python 3.13。在本目录运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

加 `-Demo` 会添加一个模拟邮箱和 `demo/` 中的虚构文件。更新时先 `git pull`，再运行同一条命令。安装后重启 Claude Desktop 和 Codex。

## 添加邮箱

双击 `setup.cmd`，按中文提示操作。各邮箱要准备什么见 [docs/ACCOUNTS.md](docs/ACCOUNTS.md)。密码只在这个窗口里输入，不要发到聊天中。

常用命令：

| 命令 | 作用 |
|---|---|
| `mailhub.cmd check` | 测试全部账号的连接 |
| `mailhub.cmd allow jaist send on` | 开放发送权限（默认关闭） |
| `mailhub.cmd roots add D:\资料` | 开放一个本地目录 |
| `mailhub.cmd log` | 查看操作记录 |
| `mailhub.cmd clean` | 清理 30 天前、没有草稿在用的附件副本 |

## 使用示例

- “找出 12 月学会的住宿发票和住宿证明，用学校邮箱写封日语报销邮件，先存草稿。”
- “发送刚才那封。”（在另一个客户端里说也可以）
- “上周谁给我发过带附件的邮件？”

## 安全规则

- 写信只建草稿。`send_draft` 必须指定草稿编号、版本、账号和用户原话。
- 任一方改动草稿后版本号加一，旧版本不能发送。在网页邮箱里直接改过草稿，也会拦下发送。
- 同一版本只会提交一次。网络中断导致结果不明时标为 `unknown`，只核实，不重发。
- `accepted` 只表示服务器已接收，不代表对方收到。
- 附件只能来自开放的目录，并检查链接和目录联接的真实位置。发送的是选定时的副本，发送前再核对 SHA-256。
- 凭据存放在 Windows 凭据管理器。操作记录不含主题、正文和凭据，但会保存发送指令原话的前 200 字。

这些规则由程序检查，只有“用户是否真的下过发送指令”依赖 AI 如实填写。不放心时可以保持发送权限关闭，自己从邮箱的草稿箱发送。

**AI 能看到什么**：搜索会返回邮件的发件人、收件人、主题和日期；打开邮件会返回正文；核对文件会返回开头的文字。这些内容会进入你正在使用的 Claude 或 Codex。附件的完整文件不会进入对话。草稿正文和附件副本以普通文件保存在 `.mailhub` 中。

## 卸载和撤销

- `mailhub.cmd remove <别名>`：移除账号并删除本机凭据。再到邮箱服务商处撤销授权码或应用授权。
- `uninstall.ps1`：只移除两个客户端里的 MailHub 条目。加 `-Data` 会在确认后删除本机数据和凭据。
- 改动客户端配置前的备份在 `.mailhub\backups`。

开发说明见 [AGENTS.md](AGENTS.md)，进度见 [docs/PROGRESS.md](docs/PROGRESS.md)，测试见 [docs/TEST_REPORT.md](docs/TEST_REPORT.md)。
