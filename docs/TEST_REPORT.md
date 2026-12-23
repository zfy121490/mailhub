# 测试报告（2026-12-23）

| 范围 | 环境 | 结果 |
|---|---|---|
| 核心、双进程、客户端配置、Outlook/Gmail 模拟 HTTP | Windows，Python 3.13 | 57 通过 |
| IMAP/SMTP 适配器，对本机真实协议服务器（pymap、aiosmtpd） | WSL，Python 3.14 | 8 通过 |
| 按已安装的客户端配置启动两个服务，跑完整场景（模拟账号） | Windows | 通过 |
| Windows 计划任务到点发出定时邮件（模拟账号）；登录窗口能弹出 | Windows | 通过 |
| 与 JAIST、QQ、Gmail 收发服务器建立 TLS 连接，不登录 | Windows | 8 台全部通过 |

覆盖的重点：同名不同日期的发票、中日文文件名和正文、旧版本被拒绝、两个进程同时发送只提交一次、发送途中进程被杀后不重发、断网、超时、收件人被拒、草稿在别处被改、目录联接越界、附件被改动、密送不泄露、操作记录不含内容；识别扫描件、定时邮件的重试/错过/取消、权限中途关闭、每个工具经 MCP 调用一遍、0.1 数据库升级。

运行方法：

```powershell
.\.venv\Scripts\python.exe -m pip install pytest aiosmtpd
.\.venv\Scripts\python.exe -X utf8 -m pytest -q
.\.venv\Scripts\python.exe -X utf8 scripts\smoke.py
```

`tests/test_imap_smtp.py` 依赖的 pymap 不支持 Windows，在 Windows 上会跳过。在 WSL 的虚拟环境中安装 `.[dev]` 后可单独运行它。

## 尚未验证

真实回复他人邮件；QQ 与 JAIST 的整理操作；Gmail 与 Outlook OAuth 的全部真实操作（JAIST、QQ、经典版 Outlook 的登录、搜索、读信、草稿、带附件发送已通过，见 PROGRESS.md）；Claude Desktop 与 Codex 应用内的实际调用；手机远程调用。
