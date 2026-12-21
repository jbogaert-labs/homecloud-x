# Mail (plugin `mail`)

As of 7-12-2026, feature "Notification centre + mail client" of Jonas' planning (6/12). A simple
mail client of our own in the web app for your **existing** mailbox. The platform is not a mail
server: the mails stay on your own server; the platform talks IMAP (reading) and SMTP (sending)
to it. No container, no extra package (Python `imaplib`, `smtplib`, `email`).

## Usage

Account menu → **Mail** (only when the plugin is on; not for guests). Add an account with your
provider's details: IMAP server and port (993 = TLS, 143 = STARTTLS), SMTP server and port
(465 = TLS, 587 = STARTTLS), user name and password (an app password for Gmail and Outlook).
Saving tests the login first; if that fails, nothing is stored.

## How

- Accounts in setting `mail_accounts` (`{user_id: [account]}`), no migration. The password is
  AES-GCM-encrypted with a key derived from the app secret (like the TMDB key), with the account
  id as associated data; it never goes back to the browser.
- Each request opens its own IMAP or SMTP connection in a thread and closes it again. No
  background task: off or unused, it costs nothing.
- A mail is **text**: HTML mails become text server-side (tags, scripts and styles removed, links
  as "text (address)"). No HTML, images or external trackers in the web app. Attachments only as
  download (`application/octet-stream`, `attachment`).
- Delete moves to the folder with `\Trash` (or erases when you are already in the trash). Sending
  puts a copy in the folder with `\Sent`.
- Mail server errors become fixed codes (`mail_auth`, `mail_unreachable`, …), never the server's
  text.
- Off = no routes (404), the page and the menu item gone, the chunk never loaded. Accounts stay.

## Later (not in this version)

HTML view in a sandboxed frame, sending attachments or saving them in Files, search,
notifications on new mail (via the bell and ntfy).

## With the ClusterForge relay cluster (Postfix)

/beheer → Plugins → Mail → Settings: **Mail relay** = the VIP of the relay cluster, port 25.

- In Mail → add or edit an account, the button **Send via the relay** appears: it sets the SMTP
  server to the relay, without encryption and without login (the relay trusts your network; the
  platform must be in "Networks allowed to relay"). Reading stays via IMAP of your mailbox. The
  relay puts its own sender on every mail.
- **Notifications by mail too** (off by default): every notification of the bell then also goes
  as mail to the user, via the relay (hook `notification_added`, in the background).
- Per account you now also choose the encryption for sending (automatic, TLS, STARTTLS, none) and
  whether to log in.
