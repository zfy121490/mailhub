# MailHub

[中文](README.md) | English | [日本語](README.ja.md)

Lets Claude and Codex manage several mailboxes together on one Windows computer: search, read, find local attachments, write drafts, send on a clear instruction, schedule, organize and summarize. Every function is a tool the AI can call directly (39 in total).

Each client starts its own local MCP process. They share accounts, drafts, version numbers, sending records and locks in `C:\Users\<user>\.mailhub`. There is no public port and no server.

## Install and update

Requires Windows and Python 3.13. Run in this folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

`-Demo` adds a simulated mailbox and the fictional files in `demo/`. To update, run `git pull` and then the same command. Restart Claude Desktop and Codex afterwards.

## Language

Messages, the setup wizard and the tool descriptions are available in Chinese, English and Japanese. By default they follow the Windows display language (English if it is none of these). To choose one:

- tell the AI "switch MailHub to English", or
- choose `6` in `setup.cmd`, or
- run `mailhub.cmd language en` (`zh`, `en`, `ja` or `auto`).

Messages change at once; tool descriptions change after Claude and Codex are restarted. The language of your mail is not affected: just say which language to write in.

## Add a mailbox

Double-click `setup.cmd` and follow the prompts. [docs/ACCOUNTS.en.md](docs/ACCOUNTS.en.md) lists what each provider needs. Type passwords only in that window, never in the chat.

| Command | Purpose |
|---|---|
| `mailhub.cmd check` | Test all accounts |
| `mailhub.cmd allow jaist send on` | Allow sending (off by default) |
| `mailhub.cmd roots add D:\Papers` | Open a local folder |
| `mailhub.cmd log` | Show the activity log |
| `mailhub.cmd clean` | Delete attachment copies older than 30 days that no draft uses |

## Functions

| Area | What it does |
|---|---|
| Read mail | Search across accounts, read messages and conversations, read attachments (PDF, Word, Excel, PowerPoint, scans, photos), find contacts |
| Find files | Search opened folders by name, content or recognized text |
| Write | New messages, replies, forwards, several attachments, sender name and signature, tables and other formatting |
| Send | Now or at a set time, cancel a schedule, verify the result |
| Organize | Read state, stars, archive, move, trash (never deletes permanently) |
| Follow up | Daily digest, conversations waiting for you or for others |
| Settings | Accounts, permissions, opened folders, name and signature, language, sign-in window |

Scheduled sending and the daily notification run from the Windows scheduled task `MailHub` every 5 minutes. The computer must be on, signed in and online. Text recognition runs on this computer.

## Examples

- "Find the hotel invoice and certificate for the December conference, write a Japanese reimbursement mail from my school account, and save it as a draft."
- "Send the one just now." (also from the other client)
- "What mail do I need to deal with today?" "Which companies have not answered me?"
- "Send this to Professor Lin at nine tomorrow morning."

## Safety rules

- Writing only creates a draft. `send_draft` needs the draft id, version, account and the user's own words.
- Any change raises the version number, and older versions cannot be sent. Sending is also stopped if the draft was edited in webmail.
- A version is submitted only once. If the network fails and the result is unclear, it is marked `unknown` and only verified, never resent.
- `accepted` only means that the server took the message, not that it was received.
- Changing permissions, opening folders, adding or removing accounts, and archiving, moving or trashing mail need the user's own words. A whole drive or the home folder cannot be opened.
- A scheduled message more than 2 hours late (adjustable) is not sent. Changing the draft cancels the schedule.
- Attachments come only from opened folders, and links are resolved to their real location. The copy made when the file was chosen is sent, after its SHA-256 is checked again.
- Credentials are kept in Windows Credential Manager. The log has no subjects, texts or credentials, but it keeps the first 200 characters of each sending instruction.

The program enforces these rules. Only whether the user really gave an instruction depends on the AI reporting it truthfully. If in doubt, leave sending off and send from the Drafts folder yourself.

**What the AI sees**: searches return senders, recipients, subjects and dates; opening a message returns its text; checking a file returns the beginning of its text. This goes into the Claude or Codex you are using. Complete attachment files do not enter the conversation. Draft texts and attachment copies are stored as ordinary files in `.mailhub`.

## Uninstall

- `mailhub.cmd remove <alias>` removes an account and its local credentials. Also revoke the authorization code or app access at the provider.
- `uninstall.ps1` removes the MailHub entries from both clients and the scheduled task. With `-Data` it also deletes local data and credentials after confirmation.
- Backups of the client configurations are in `.mailhub\backups`.

The development notes ([AGENTS.md](AGENTS.md), [progress](docs/PROGRESS.md), [tests](docs/TEST_REPORT.md)) are in Chinese.

## License

[MIT](LICENSE)
