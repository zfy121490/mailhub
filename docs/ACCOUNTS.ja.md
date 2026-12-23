# 各メールボックスの準備

[中文](ACCOUNTS.md) | [English](ACCOUNTS.en.md) | 日本語

AI にアカウントの追加とログイン画面の表示を頼むか、`setup.cmd` で「1 アカウント追加」を選びます。パスワードと認証コードはこれらの画面にだけ入力してください。OAuth を使う Outlook と Gmail はアプリケーション ID やファイルが必要なため、`setup.cmd` で追加します。

## JAIST

**最も簡単な方法**：「JAIST メール、学内または SSL-VPN のみ」を選び、学内パスワードを使います。学外ではネットワークにより SSL-VPN が必要な場合があります。

**そのサーバーに接続できない場合**は Mail-Direct-Access（Mail-DA）を使います。

1. Mail-DA にログインし、Service Status を Enable にします。学外からこのページを開くには VPN またはワンタイム パスワードが必要です。
2. Password Prefix（`XXXX-XXXX-XXXX-XXXX:` の形式。末尾のコロンも含む）をコピーします。
3. 「JAIST メール、学外でも利用可」を選びます。ユーザー名は学内ユーザー ID、パスワードは Password Prefix の直後に学内パスワードを続けたものです。

Mail-DA は 30 日間使わないと自動で停止するため、その場合は再度 Enable にします。Webmail で IMAP をオフにしている場合は、先にオンにしてください。

参照：<https://www.jaist.ac.jp/iscenter/mail/info/>（2026-12-23 時点でメンテナンス中のため、アーカイブ版を参照）。

## QQ メール

Web 版 QQ メールの設定で IMAP/SMTP を有効にし、認証コード（授权码）を発行してセットアップ画面に入力します。QQ のパスワードは使いません。JAIST の案内によると、QQ から JAIST へのメールは届かないことがあります。

## Gmail

- **アプリ パスワード（手順が少ない）**：2 段階認証を有効にし、<https://myaccount.google.com/apppasswords> で 16 文字のパスワードを発行して「Gmail（アプリ パスワード）」を選びます。Google はこの方法を推奨しておらず、Google のパスワードを変更すると使えなくなります。
- **OAuth（権限が細かい）**：Google Cloud でプロジェクトを作成して Gmail API を有効にし、「デスクトップ アプリ」の OAuth クライアントを作成して JSON をダウンロードし、「Gmail（OAuth）」を選びます。公開ステータスが Testing だと認証は 7 日で切れるため、In production に変更して再ログインします。JSON ファイルはこのリポジトリに入れないでください。

## 個人用 Outlook.com

**推奨：従来の Outlook。** PC で Outlook (classic) を開いてログインし、「従来の Outlook でログイン済みのメール」を選んでアドレスを入力します。パスワードは不要です。従来の Outlook はインストールとログインを維持する必要がありますが、画面を開いておく必要はありません。

**別の方法：自分でアプリを登録（OAuth）**

1. <https://entra.microsoft.com> の「アプリの登録」で、「個人用 Microsoft アカウントのみ」を対象に新規登録します。
2. 「認証」でプラットフォーム「モバイル アプリケーションとデスクトップ アプリケーション」を追加し、リダイレクト URI を `http://localhost` にして、パブリック クライアント フローを許可します。
3. Microsoft Graph の委任されたアクセス許可 `Mail.ReadWrite`、`Mail.Send`、`User.Read` を追加します。
4. 「アプリケーション（クライアント）ID」をセットアップ画面に入力します。これはパスワードではありません。

ディレクトリ（テナント）のないアカウントではアプリを登録できなくなりました。作成時に Azure への申し込みを求められることがあります。カード登録や費用が関わる場合は、いったん止めて確認してください。
