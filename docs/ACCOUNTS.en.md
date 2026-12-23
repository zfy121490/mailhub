# Preparing each mailbox

[中文](ACCOUNTS.md) | English | [日本語](ACCOUNTS.ja.md)

The AI can add an account and open the sign-in window, or choose "1 Add account" in `setup.cmd`. Type passwords and authorization codes only in those windows. Outlook and Gmail through OAuth need an application ID or file, so add them with `setup.cmd`.

## JAIST

**Simplest**: choose "JAIST mail, on campus or SSL-VPN only" and use your school password. Off campus this may need SSL-VPN, depending on the network.

**If that server cannot be reached**, use Mail-Direct-Access (Mail-DA):

1. Sign in to Mail-DA and set Service Status to Enable. Off campus the page needs VPN or a one-time password.
2. Copy the Password Prefix (like `XXXX-XXXX-XXXX-XXXX:`, including the final colon).
3. Choose "JAIST mail, also works off campus". The user name is your JAIST user ID; the password is the Password Prefix directly followed by your school password.

Mail-DA is disabled after 30 days without use; enable it again. If IMAP was turned off in Webmail, turn it on first.

Source: <https://www.jaist.ac.jp/iscenter/mail/info/> (archived version; the page was under maintenance on 2026-12-23).

## QQ Mail

Turn on IMAP/SMTP in the settings of QQ webmail, generate an authorization code (授权码) and enter it in the wizard. Do not use the QQ password. JAIST notes that mail from QQ to JAIST sometimes does not arrive.

## Gmail

- **App password (fewer steps)**: turn on 2-Step Verification, create a 16-character password at <https://myaccount.google.com/apppasswords>, and choose "Gmail (app password)". Google does not recommend this method, and the password stops working when the Google password changes.
- **OAuth (finer permissions)**: create a Google Cloud project, enable the Gmail API, create a "Desktop app" OAuth client and download its JSON, then choose "Gmail (OAuth)". In publishing status Testing the authorization expires after 7 days; switch to In production and sign in again. Do not put the JSON file in this repository.

## Personal Outlook.com

**Recommended: classic Outlook.** Open Outlook (classic), sign in to the mailbox, then choose "Mailbox already signed in to classic Outlook" and enter the address. No password is needed. Classic Outlook must stay installed and signed in, but its window need not be open.

**Alternative: register your own app (OAuth)**

1. At <https://entra.microsoft.com>, open "App registrations" and create one for "Personal Microsoft accounts only".
2. Under "Authentication", add the platform "Mobile and desktop applications" with redirect URI `http://localhost`, and allow public client flows.
3. Add the delegated Microsoft Graph permissions `Mail.ReadWrite`, `Mail.Send` and `User.Read`.
4. Copy the "Application (client) ID" into the wizard. It is not a password.

Microsoft no longer lets accounts without a directory (tenant) register apps. Creating one may require signing up for Azure; stop and think before entering a card or accepting costs.
