# Getting started

A short explanation for whoever gets an account on the platform (family, friends). No technical
knowledge needed. The address is **https://media.example.com**.

## 1. Logging in

1. Open https://media.example.com in your browser.
2. Log in with the e-mail address and the password you got from the admin.
3. Choose your own password right away: **Account → Change password**.
   Changing it later also disconnects your apps and linked devices, unless you untick that.
4. Extra safe (recommended): turn on **two-step verification** under **Account**. You scan a QR
   code with an app such as Google Authenticator, Microsoft Authenticator or Aegis.

Can't log in any more? On the login page click **Forgot password or can't log in?** You get a
code; give it to the admin, who then resets your account.

## 2. Logging in with your fingerprint (passkey)

Rather not type a password? Go to **Account → Passkeys → Add passkey** on your phone or laptop.
Then choose **Log in with a passkey** on the login page and your fingerprint, face or PIN is
enough. More explanation: [passkeys.md](passkeys.md).

## 3. The app on your phone or computer

The page **Apps** (https://media.example.com/apps) has the apps to download:

| Device | What |
|---------|-----|
| Android | The platform app: watch movies and series, files, and upload photos automatically |
| iPhone and iPad | Open the address in Safari → share button → **Add to Home Screen** |
| Windows, Mac, Linux | The desktop app, or just the browser |
| TV (LG webOS) | The TV app; ask the admin for help installing it |

Prefer the **Nextcloud app** (Android, iPhone, computer)? That works too: choose
`https://media.example.com` as server, the app opens a login page itself.

## 4. Keeping photos automatically

- **Android app:** under **Sync** turn on the switch **Upload photos and videos from the camera
  automatically**. New photos and videos arrive every hour in the folder **Camera uploads** (by
  default only over Wi-Fi).
- **Nextcloud app (Android or iPhone):** turn on **Auto upload** for your camera.

You then see your photos under **Photos**, by date, on the map and in albums.

## 5. Sharing something

Right-click a folder or file (or the three dots) and choose **Share…**:

- **With someone on the platform:** choose the name and whether that person may only view or also
  edit. It appears for that person under **Shared with me**.
- **With someone without an account:** create a **public link**. Optionally give it a password
  and an end date. With **Upload only** someone can send you files without seeing anything (handy
  for photos of a party).

A link stops working right away when you remove it in the same window.

## 6. Calendar and contacts on your phone

Your calendar and contacts are on the platform and sync with your phone:

1. Create an **app password**: **Account → Apps and sync**. Your normal password does not work
   here.
2. **Android:** install DAVx⁵, choose "Login with URL and user name", fill in
   `https://media.example.com`, your e-mail address and the app password.
3. **iPhone:** Settings → Calendar → Accounts → Other → CalDAV account, server
   `media.example.com`, your e-mail address and the app password. For contacts the same with
   CardDAV.

In the browser you find them under **Calendar**. More explanation:
[agenda-contacten.md](agenda-contacten.md).

Under **Connect** you can also share your calendar with your family (read or edit) and subscribe
to an outside calendar, such as public holidays or the school calendar.

## 7. Good to know

- **Recent** (above the list of your files) shows what you changed last.
- Give a folder or file a star with **Add to favourites** in its menu; you find them again under
  **Favourites**, next to Recent.
- **New** creates a folder, document, spreadsheet, presentation, text file or note.
- **Today** (at the top of the menu) puts your appointments and tasks of today, your latest files
  and new comments on one page. With the checkbox at the bottom it is your first page after
  logging in (in that browser).
- **Activity** (also next to Recent, and at the top of every folder) shows who added, changed,
  moved, deleted or shared what, also in folders you share with others. Filter on who (only
  others, only you) and what (added, changed, deleted, shared).
- **Comments** in the menu of a folder or file: a little conversation for everyone who sees it.
  The others get a notification. A balloon with the count is next to the name; a click on it
  opens the conversation. Type **@** and a name to mention someone who sees it: they get their own
  notification ("… mentioned you in …"). With the keyboard: **C** opens the comments of what you
  selected, **A** the activity of the folder (**?** shows all shortcuts).
- On **Today** you tick off a task right away.
- **Versions…** of a text file: **Compare** puts an earlier version next to the current one, with
  what was removed and what was added.
- Deleted? It is still in the **Trash** and you can restore it there, until the retention period
  is over (the admin sets it) or until you empty the trash.
- The bell at the top right tells you when someone shares something with you, writes a comment,
  or when your storage is almost full.
