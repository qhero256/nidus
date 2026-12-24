# Nidus on your phone

🇬🇧 **English** · 🇪🇸 [Español](MOVIL.md)

Your phone uses the Nidus on your PC: chat, sending files, your cloud, remote desktop and settings. Everything goes straight between the two,
encrypted and with no server in between. The PC has to be on, with Nidus open, and both on the same Wi-Fi (or on your VPN).

The app uses your phone's language and the pages use the one chosen on the PC (**Settings → Language**). The names in bold are the ones you will
see in English.

## Link a phone

1. On the PC, open Nidus → **Your phone**, turn on access and press **Link a phone**.
2. Point the phone's camera at the QR code and open the address.
3. The browser warns you that the connection is not private. That is normal, because your own PC makes the certificate: **Advanced → Proceed** (on
   iPhone, **Show Details → visit this website**).
4. **Android:** download the app, open it and press **Link**. The first time, Android asks for permission to install apps from that source.
   **iPhone:** press **Link** and, if you want an icon, **Share → Add to Home Screen**.

The code works for one phone only and expires after 10 minutes. Do it on your home Wi-Fi, not on a public one: in that first step the browser
cannot check that the PC is yours. The Android app does check it, when linking and on every connection.

To remove a phone: **Your phone → ✕** on the PC, or **Settings → Unlink** on the phone. If you lose it, remove it from the PC: it stops working
at once. A phone that is not used for 90 days is removed by itself.

## What the Android app does and the browser does not

- «Share» from any app (photos, files, text) to your PC.
- What you download goes to `Downloads/Nidus`.
- It tells you about messages, transfers and backup problems. It looks every 15 minutes or more, as Android decides, and only on Wi-Fi.
- It finds the PC by itself if its address changes.

You need Android 10 or newer. When there is a new version, the app says so in **Settings**: download it, tap the notification, open the «Nidus»
folder and then «Nidus.apk». It installs on top and nothing is lost.

## The store apps (coming soon)

- They do the same and they also use the Nidus on your PC. In exchange for being on Google Play and the App Store, they show **a few ads** (Google
  AdMob): a strip at the top of Home, Restore, Activity and Settings and, once in a while, a full-screen one when you go back to Home. Never in
  the chat, in remote desktop or during a transfer.
- Where the law requires it, they ask you first. You can change it in **Settings → Ad privacy**. Google does not get your files, your messages or your keys.
- The iPhone app has no «Share» and does not notify you while it is closed.
- The Android app that your PC gives you has **no ads** and nothing from Google.

## If it does not connect

- **Windows:** the first time, the firewall asks about Python. Allow **private networks**.
- Some guest Wi-Fi networks do not let devices see each other: use the main one.
- On iPhone, if the address of the PC changes, go to `https://<PC-name>.local:8767`.

## What it does not do

- It does not copy your camera by itself: you upload photos by choosing them or with «Share».
- It does not download whole folders from the cloud, only files.
- It does not work away from home without a VPN. The chat between two PCs with Nidus does work over the internet.
- The app does not read the QR code itself: use the phone's camera, or let the app look for your PC and type the code.
- It is not on Google Play or the App Store yet. Until then, your own PC gives you the Android app when
  you link it, and on iPhone you use the web page, without notifications or «Share».

## What has been tested (2026-12-24)

In an Android 16 emulator: linking, the eight sections, downloading, uploading, sharing, notifications, the back button, the dark theme, the PC
turned off, a change of address and unlinking from both sides. In another one with Android 10 (with an old built-in browser): the notice to
update it, linking, rotating, sharing long texts, downloading a 250 MB file, the PC turned off, a change of address and a failure of the key store.
In emulators with Android 13, 15 and 16, with the app your PC gives you and with the store one: linking, going through the sections, receiving a file
from the PC, donating only from its button, the test ads where they belong (store app only) and unlinking. In Android 11, the notice to update the built-in browser.
In a simulated iPhone 17: linking, the sections, receiving a file from the PC (and retrying on its own a download that gets cut),
donating only from its button, the test ads where they belong and unlinking.
**Not tested:** a real phone, and Android 12 and 14.
