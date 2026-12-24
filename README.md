<div align="center">

### 🇬🇧 English &nbsp;·&nbsp; [🇪🇸 Español](README.es.md)


<img src="web/icono.svg" width="110" alt="Nidus logo">

# Nidus

### Your files, safe. A live copy of your PC in your own cloud.

Live backup to Google Drive, OneDrive, Dropbox, MEGA… · send files from PC to PC · private chat · remote desktop · your phone

Made by **Qhero** · [qhero.net](https://qhero.net) · [Legal notice](LEGAL.md)

[![License: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-2ed573.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-22c7d6.svg)
![Linux, Windows and macOS](https://img.shields.io/badge/Linux%20·%20Windows%20·%20macOS-f5a524.svg)
![No accounts, no ads](https://img.shields.io/badge/no%20accounts-no%20ads-2ed573.svg)


<img src="docs/img/inicio.png" width="860" alt="Nidus home screen: everything is protected, with two folders copied live to the cloud">

</div>

---

> [!NOTE]
> 🌍 Nidus speaks **14 languages**: English, Spanish, Portuguese, French, Italian, Turkish, Greek, Arabic, Persian, Hindi, Indonesian, Filipino,
> Japanese and Chinese. It uses the one your computer uses; you can pick another in **Settings → Language**. The legal texts, the installers, this
> page and the guides are in English and Spanish. Something sounds wrong in your language? [Tell us](https://qhero.net/contactanos/).

## 🤔 What is Nidus?

A disk can fail any day. **Nidus keeps a copy of your files in the cloud you already have**, and keeps it up to date by itself.

1. You choose what to protect: a whole disk, some folders or a few files.
2. You connect your cloud: Google Drive, OneDrive, Dropbox, MEGA…
3. That's it. Whatever you change on your PC is copied a few seconds later.

And if you delete something by mistake, **Nidus does not delete it from your cloud**: it moves it to a separate folder, with the date, so you
can get it back.

It also sends files straight from one PC to another, with no middleman, and has a private chat, remote desktop and access from your phone.

## 📥 Install Nidus (1 minute)

Choose your system. You do not need an administrator password, and everything stays in **your** account.

### ⚡ Option 1: one command (nothing to download by hand)

**🐧 Linux and 🍎 macOS.** Open a terminal, paste this line and press <kbd>Enter</kbd>:

```bash
curl -fsSL https://raw.githubusercontent.com/qhero256/nidus/main/install.sh | sh
```

- On **Linux**, open the terminal with <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>T</kbd> and paste with <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>V</kbd>.
- On a **Mac**, press <kbd>⌘</kbd>+<kbd>Space</kbd>, type `Terminal` and press <kbd>Enter</kbd>. Paste with <kbd>⌘</kbd>+<kbd>V</kbd>.

**🪟 Windows 10 and 11.** Press <kbd>Start</kbd>, type `PowerShell`, open it, paste this line and press <kbd>Enter</kbd>:

```powershell
irm https://raw.githubusercontent.com/qhero256/nidus/main/install.ps1 | iex
```

Nidus opens when it finishes. 🎉 From then on, find it in your applications menu (on a Mac, in *Applications* inside your home folder).
**To update, run the same line again:** your clouds and settings stay.

> [!TIP]
> Like to read a script before running it? Open [install.sh](install.sh) or [install.ps1](install.ps1): they are short. They download the
> latest version from this page, check its SHA-256 fingerprint and copy it to one folder.

### 📦 Option 2: download the ZIP

| Your system | 1. Download | 2. Unzip it | 3. Double-click |
|---|---|---|---|
| 🪟 **Windows** | [**⬇ Nidus-Windows.zip**](https://github.com/qhero256/nidus/releases/latest/download/Nidus-Windows.zip) | Right-click → **Extract All** | `Nidus.bat` |
| 🐧 **Linux** | [**⬇ Nidus-Linux.zip**](https://github.com/qhero256/nidus/releases/latest/download/Nidus-Linux.zip) | Right-click → **Extract here** | `Nidus.sh` (choose **Run**) |
| 🍎 **macOS** | [**⬇ Nidus-Mac.zip**](https://github.com/qhero256/nidus/releases/latest/download/Nidus-Mac.zip) | Double-click it | `Nidus.command` |
| 🤖 **Android** | 🔜 **Coming soon** to Google Play | | |
| 📱 **iPhone and iPad** | 🔜 **Coming soon** to the App Store | | |

Put the folder wherever you like, even on a USB stick, and keep it: Nidus lives there.

> [!NOTE]
> The first time, your system may warn you, because Nidus is not in its store:
> - **Windows** («Windows protected your PC»): **More info → Run anyway**.
> - **macOS:** open **System Settings → Privacy & Security**, scroll down and press **Open Anyway**. On macOS 14 or older you can also
>   right-click `Nidus.command` → **Open**.
> - **Linux:** if double-clicking only shows text, open a terminal in that folder and type `./Nidus.sh`.

**Does it need anything else?** Python 3.10 or newer. Most Linux systems have it, and on Windows Nidus installs it by itself. On a Mac, get it
from [python.org](https://www.python.org/downloads/macos/) (the one that comes with macOS is older).

## 🖱️ How to use it

**1. Connect your cloud.** Open **Clouds**, choose yours and sign in on its own page.

<img src="docs/img/nubes.png" width="860" alt="The clouds screen, with the space left in each one">

**2. Choose what to protect.** In **Home**, press **+ Protect drives, folders or files**. Nidus tells you how much it is
going to upload and whether it fits before it starts.

**3. Forget about it.** Nidus starts with your PC (you can turn that off in **Settings**) and stays as an icon next to the clock.

**Need a file back?** Open **Restore**: find a file, an older version or something you deleted, or bring everything back to a new PC.

### 📤 Send files from PC to PC

<img src="docs/img/enviar.png" width="860" alt="The send screen, with the computers found on the network">

- **In the same house or office:** Nidus finds the other computers by itself. It also works with the [LocalSend](https://localsend.org) app.
- **Over the internet:** give the other person your full username, something like `@ana#ybndrfg8`, or your link. The files travel encrypted, straight between the two PCs.
- Files from the internet never arrive without your permission: Nidus always asks first.

### 💬 And also

| | What | How it works |
|---|---|---|
| 💬 | **Chat** | Messages and files between two PCs with Nidus, over your network, the internet or Bluetooth, encrypted end to end. No sign-up: you get a username like `@ana#ybndrfg8`, and nobody else can have its code |
| 🖥️ | **Remote desktop** | See and control another PC of yours. It is off until you turn it on, and it asks for a key and permission |
| 📱 | **Your phone** | The Android and iPhone apps are **coming soon** to the stores. Until then, link your phone with a QR code: see the [phone guide](docs/PHONE.md) |

## ❌ Remove Nidus completely

Want it gone, as if it had never been installed? Do it the same way you installed it.

**🐧 Linux and 🍎 macOS, installed with one command:**

```bash
curl -fsSL https://raw.githubusercontent.com/qhero256/nidus/main/install.sh | sh -s -- --remove
```

**🪟 Windows, installed with one command:** **Start → Settings → Apps → Installed apps → Nidus → Uninstall**. Or, in PowerShell:

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/qhero256/nidus/main/install.ps1))) -Remove
```

**📦 Installed from the ZIP:** open the Nidus folder and:

| Your system | Do this |
|---|---|
| 🪟 **Windows** | Double-click `Desinstalar.bat` |
| 🍎 **macOS** | Double-click `Desinstalar.command` |
| 🐧 **Linux** | Open a terminal in that folder and type `./Nidus.sh --desinstalar` |

Type <kbd>y</kbd> and press <kbd>Enter</kbd> when it asks. Nidus closes and removes **itself, its settings, its keys, the clouds you
connected in it, its menu entry, its automatic start and its own folder**. If it installed Python on your Windows PC, it offers to remove it too.

**What stays, because it is yours:** your files, everything already in your cloud, and what you received from other people. If you used an
*encrypted cloud*, its key is saved in your home folder: without it nobody can open those files, not even you.

<details>
<summary><b>Is there really no trace left?</b></summary>

Nothing that Nidus created stays on your PC. Three small things belong to other programs, so Nidus does not touch them:

- **Your browser:** if the Nidus window opened in Edge or Chrome, the history may keep the address `127.0.0.1:8766`.
- **The Windows firewall:** if you allowed Python on your network when it asked, that rule may remain.
- **Your cloud account:** Google, Microsoft and others keep a list of authorized apps. You can remove **rclone** (the engine Nidus uses) there.

The ZIP you downloaded, if you still have it, is yours to delete.
</details>

## ✅ What it can do and ❌ what it can't

An honest list, so you know what to expect.

**✅ It can:**

- Copy whole disks, folders or single files, live, and check them all every day.
- Use Google Drive, OneDrive, Dropbox, Box, pCloud, Yandex Disk, MEGA, Proton Drive, Koofr, Nextcloud, FTP, SFTP, a network folder, and dozens
  more through [rclone](https://rclone.org).
- Join several clouds into one big one, or add an encrypted cloud where not even the provider can read your files.
- Keep going when a file is damaged, in use or locked: it copies the rest, leaves out what truly can't be copied and tells you why.
- Pause by itself when a disk is unplugged or the internet goes down, tell you, leave your cloud untouched, and continue when it comes back.

**⚠️ It can, with limits:**

- **Your cloud fills up.** Nidus never deletes anything there, so old versions pile up. If it gets full,
  the copy pauses, tells you and waits: you can buy more space, add another cloud (nothing is uploaded again) or delete old versions.
- **Files are not encrypted in your cloud** unless you use an *encrypted cloud*. Choose it at the start: changing later means uploading again.
- **Remote desktop** on Linux needs an X11 session (not Wayland). On Windows it cannot control the administrator permission windows.
- **From outside your home,** the phone needs a VPN. Sending files and chatting between PCs does work over the internet.
- **Sending over the internet** on Windows needs an Intel or AMD PC (not ARM).

**❌ It can't:**

- Replace a second copy of what matters most. No backup is infallible: check from time to time that you can recover your files.
- Recover files you lost before installing it.
- Chat in groups, or make video calls.

**🧪 What has been tested:** it is developed and used on **Linux Mint 22.3**. With each version, every test, plus installing, opening and removing it,
runs on **Ubuntu, Windows and macOS** on GitHub's servers. **Not tested yet:** physical phones (only emulators, with Android 10, 13, 15 and 16,
and a simulated iPhone), Bluetooth between two PCs, and remote desktop on Windows and macOS. If you try it, tell us in an *Issue*.

## ❓ Questions

<details>
<summary><b>Does Qhero see my files?</b></summary>

No. There are no Qhero servers. Your copies go straight from your PC to your own cloud, and what you send goes straight to the other PC. Nidus
has no accounts and no usage statistics, and no ads on the PC.
</details>

<details>
<summary><b>Is it free?</b></summary>

Yes, completely. It is free software under the GPL-3.0 license. You only pay for your cloud, if you need more space than it gives for free. If
Nidus helps you, you can support it with a donation (the ❤️ button).
</details>

<details>
<summary><b>Will it slow down my PC?</b></summary>

It is built not to: it runs with low priority and only copies what changed. The first copy is the long one, because it uploads everything. You can
pause it at any time or limit its speed in **Settings**.
</details>

<details>
<summary><b>What happens if I turn off the PC halfway?</b></summary>

Nothing is lost. When you turn it on, Nidus looks for what changed and carries on.
</details>

<details>
<summary><b>How do I recover everything on a new PC?</b></summary>

Install Nidus on the new PC, connect the same cloud and press **Traer mis archivos de la nube** (bring my files from the cloud) in
**Home**. When it finishes, the live copy carries on from there, without uploading everything again.
</details>

<details>
<summary><b>Windows says it does not know the program. Is it a virus?</b></summary>

No. Windows shows that warning for any program without a paid signature. The code is all here, and you can check your download against
[SHA256SUMS](https://github.com/qhero256/nidus/releases/latest/download/SHA256SUMS).
</details>

<details>
<summary><b>Something does not work. What do I do?</b></summary>

Open **Activity** in Nidus: it says what failed. Then open an *Issue* on this page with that text, your system and what you were doing.
Remove first any name or folder you do not want to make public.
</details>

## 🔒 Security

- **Only your window controls Nidus.** Its page only answers inside your PC and asks for a random key, so no website can use it.
- **Encrypted from PC to PC.** Files, chat and remote desktop between two Nidus travel encrypted, and each PC proves who it is.
- **Off until you turn them on:** remote desktop, phone access and sending over the internet.
- **Checked downloads.** rclone, dumbpipe, Python and the libraries have a fixed version and fingerprint; if it does not match, Nidus does not use it.
- **Your keys are never uploaded,** even if you protect the folder they are in.

The fingerprint protects you from a damaged download, not from someone taking over this page. More details, and how to report a problem in
private: [SECURITY.md](SECURITY.md).

## 🧑‍💻 For the curious

```mermaid
flowchart LR
    PC["🖥️ Your files"] -->|live| N["Nidus"]
    N -->|rclone| M["☁️ Datos PC<br>(mirror)"]
    N -->|deleted and old versions| R["☁️ Respaldo PC<br>(with the date)"]
    N <-->|LocalSend, same network| O["🖥️ Another PC"]
    N <-->|iroh / dumbpipe, internet| O
    N <-->|HTTPS, same network| T["📱 Your phone"]
```

<details>
<summary><b>Commands, folders and how to build it</b></summary>

| Where | Linux | Windows | macOS |
|---|---|---|---|
| Nidus (installed with one command) | `~/.local/share/nidus-app` | `%LOCALAPPDATA%\Programs\Nidus` | `~/Library/Application Support/Nidus` |
| Your settings, contacts and chat | `datos/`, inside that folder | the same | the same |

- **Written in Python** with the standard library. pystray, Pillow and watchdog are optional; Nidus downloads them the first time.
- **From the source code:** `git clone https://github.com/qhero256/nidus && cd nidus && python3 nidus.py`
- **Tests:** `cd tests && python3 -m unittest test_nidus`
- **Packages:** `python3 herramientas/empaquetar.py` creates the three ZIPs in `dist/`.
- **Android app:** Java without Gradle; `python3 herramientas/apk.py` builds it with the Android SDK and your own key.
- The code and its comments are in Spanish.

</details>

## ❤️ Support the project

Nidus is free and has no ads on the PC (the Google Play and App Store apps will have a few). If it saved your files one day, you can help from the **Apoyar a Qhero** button, or by telling someone about it and
leaving a ⭐ here.

## 🙏 Credits

Nidus stands on the work of others: [rclone](https://rclone.org) (the clouds), [LocalSend](https://localsend.org) (its protocol for the local
network), [iroh](https://iroh.computer) and [dumbpipe](https://github.com/n0-computer/dumbpipe) (direct connections),
[pkarr](https://github.com/pubky/pkarr) (the directory), [pystray](https://github.com/moses-palmer/pystray), [Pillow](https://python-pillow.org)
and [watchdog](https://github.com/gorakhargosh/watchdog). Their licenses are in [web/licencias.txt](web/licencias.txt).

## 📄 License

[GPL-3.0-or-later](LICENSE) · Copyright © 2026 Qhero ([qhero.net](https://qhero.net)). You can use it, share it and change it; keep the credit
and say what you changed. Details in the [legal notice](LEGAL.md).
