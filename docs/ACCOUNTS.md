# 各邮箱的准备工作

中文 | [English](ACCOUNTS.en.md) | [日本語](ACCOUNTS.ja.md)

可以让 AI 添加账号并打开登录窗口，也可以自己在 `setup.cmd` 中选“1 添加账号”。密码、授权码只输入到这些窗口。Outlook 和 Gmail（OAuth）需要应用编号或文件，请用 `setup.cmd` 添加。

## JAIST

**最简单**：选“学校邮箱，仅校内或 SSL-VPN”，直接用学校密码。校外是否需要 SSL-VPN 取决于网络。

**连不上时**改用 Mail-Direct-Access（Mail-DA）：

1. 登录学校的 Mail-Direct-Access（Mail-DA），把 Service Status 设为 Enable。校外访问该页面需要 VPN 或一次性密码。
2. 复制页面上的 Password Prefix（形如 `XXXX-XXXX-XXXX-XXXX:`，包括末尾冒号）。
3. 在向导中选“学校邮箱，校外也能用”，用户名填学校用户 ID，密码填“Password Prefix 紧接学校密码”。

Mail-DA 连续 30 天没有访问会自动停用，重新 Enable 即可。Webmail 中若关闭过 IMAP，要先打开。

设置依据：<https://www.jaist.ac.jp/iscenter/mail/info/>（2026-12-23 该页在维护，参照的是存档版本）。

## QQ 邮箱

在网页版 QQ 邮箱的设置中开启 IMAP/SMTP 服务，生成授权码，在向导中输入授权码。不要用 QQ 密码。

JAIST 官方提示：QQ 邮箱发往 JAIST 的邮件有时无法送达。

## Gmail

- **应用专用密码（步骤少）**：开启 Google 两步验证，在 <https://myaccount.google.com/apppasswords> 生成 16 位密码，向导中选“Gmail（应用专用密码）”。Google 不推荐这种方式；修改 Google 密码后它会失效。
- **OAuth（权限更细）**：在 Google Cloud 建项目，启用 Gmail API，创建“桌面应用”OAuth 客户端并下载 JSON，向导中选“Gmail（OAuth）”。发布状态为 Testing 时授权 7 天后过期，需要改为 In production 后重新登录。JSON 文件不要放进本仓库。

## 个人 Outlook.com

**推荐：经典版 Outlook。** 在电脑上打开 Outlook (classic) 并登录该邮箱，再在向导中选“已在经典版 Outlook 中登录的邮箱”，填地址即可，不需要密码。经典版要保持安装和登录，不必一直开着窗口。

### 备选：自己注册应用（OAuth）

需要自己的 Microsoft 应用编号：

1. 登录 <https://entra.microsoft.com>，进入“应用注册”并新建。账户类型选“仅个人 Microsoft 帐户”。
2. “身份验证”中添加平台“移动和桌面应用程序”，重定向 URI 填 `http://localhost`，并允许公共客户端流。
3. API 权限添加 Microsoft Graph 委托权限 `Mail.ReadWrite`、`Mail.Send`、`User.Read`。
4. 复制“应用程序（客户端）ID”，填到向导中。它不是密码。

Microsoft 已不允许在没有目录（租户）的情况下注册应用。如果账号没有目录，页面会要求先创建，过程中可能要求开通 Azure。涉及绑卡或费用时请先停下确认。
