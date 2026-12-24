# Passkeys

Sign in without a password with a passkey: fingerprint or face on your phone or laptop, Windows
Hello, or a security key. The platform does the WebAuthn check itself (`api/app/webauthn.py`),
without an extra library.

## Using them

1. Go to **Account → Passkeys** and choose **Add passkey**. Your browser asks for your
   fingerprint, face or PIN. Give the passkey a name (e.g. "Phone").
2. The sign-in page then shows **Sign in with a passkey**. You do not type a name or password;
   the passkey says who you are.
3. You can remove a passkey under **Account → Passkeys**. Your password (and 2FA) keeps working.
4. When an admin sets a new password for you or resets your account, your passkeys are removed too.
   Add them again after signing in.

A passkey replaces the password and the 2FA code: the browser always requires your fingerprint,
face or PIN (user verification), so it already is a second factor.

## Requirements

- The page must be open over **https** (such as `https://media.example.com`). Over
  `http://192.168.1.146` in the LAN the sign-in page does not show the button: browsers only
  allow passkeys on https or on `localhost`.
- A passkey belongs to the **domain name** on which you created it. A passkey created on
  `media.example.com` does not work on another address.

## What is logged

- Signing in with a passkey is in the security log as a normal sign-in, and gives a "new sign-in"
  notification on an unknown device.
- Adding and removing are in the log as `passkey_added` and `passkey_removed`.

## Technical

- Supported: ES256, EdDSA and RS256; attestation `none` (the make of the device is not checked).
- The challenge is signed with the app's secret key and can be used only once. The passkey's
  counter is tracked to recognise copied keys.
- Table `passkey`, migration `0030`. Going back to a version without passkeys
  (`app.cli db-downgrade`) deletes the passkeys; signing in with a password keeps working.
