# Security policy

🇬🇧 **English** · 🇪🇸 [Español](SECURITY.es.md)

Nidus looks after your files, keeps the keys of your clouds and accepts connections from other computers. Security is the first rule of the project:
when in doubt, the safer option wins.

## Reporting a problem

Please **do not open a public issue** for a vulnerability. Use GitHub's *Report a vulnerability* button (Security → Advisories) on this repository.
Say what you did, what happened and, if you can, how to reproduce it. You will get an answer within a week; fixes for confirmed problems come before
any new feature. Only the latest version receives fixes.

## Threat model

| Who | Wants to | What stops them |
|---|---|---|
| A website you visit | Control Nidus from your browser | The window only answers on `127.0.0.1`, checks `Host` and asks for a random key on every call. The key is handed over with a one-use pass that expires in 60 seconds |
| Another user of the same PC | Use your Nidus or read your keys | The same key; settings and keys are stored with permission for your user only |
| Someone on your network | Pretend to be your contact | Before sending anything, Nidus compares the certificate fingerprint of the other PC; each transfer is signed. Whoever receives it sees «Tu contacto» or «Sin comprobar» (your contact, not verified) |
| Someone on the internet | Get between two PCs | End-to-end encryption (QUIC with iroh; TLS 1.3 for chat, desktop and phone), and both sides sign the whole conversation. If the key of a contact changes, nothing is sent |
| Someone who pretends to be your `@username` | Receive your messages and files | What identifies you is the code (`@ana#ybndrfg8`), which is derived from your public key: another key cannot have it. Anyone can use the name alone, so Nidus asks to confirm the full username. Someone could occupy your entry in the directory, but your contacts keep reaching you |
| Whoever sends you something | Write outside your folder, overwrite files or fill the disk | Names are cleaned, nothing is overwritten and the size is limited. Over the internet Nidus always asks |
| A malicious name or message | Run commands or put code in the window | Other people's text never becomes part of a command, and the window escapes everything it shows (with a strict content policy) |
| Someone trying keys | Enter by remote desktop or phone | Both are off by default. Limited attempts, keys that change, permission on the PC, a notice always in sight and a button to cut the connection. Short keys are checked with SPAKE2+, so they never travel |
| A tampered download | Replace rclone, dumbpipe, Python or a library | HTTPS, and a version and SHA-256 fixed in the code. If it does not match, it is neither kept nor run |

## Design rules

- **Nothing is ever deleted from your cloud.** Deleted files and old versions go to another folder.
- **A failing disk does not count as a deletion:** if a disk disappears or cannot be read, Nidus does not touch its copy.
- **Keys are never uploaded:** Nidus's own data, `rclone.conf` and signing keys are left out of every copy, even if you choose their folder.
- **rclone** only listens on `127.0.0.1`, with a random user and password on every start.
- **No administrator:** Nidus runs as your user. It only asks for your password when you request something that needs it, in the system's own window.
- **The phone** can only ask for a closed list of things, and each phone has its own permission, which you can remove from the PC.

## What you should know

- **Copies are not encrypted** in your cloud unless you use an *encrypted cloud*.
- **The chat history and settings are not encrypted on your PC:** whoever gets into your user account can read them. A program running as your user
  can too.
- **The first time you open the phone page,** the browser cannot check that the PC is yours: do it on your home Wi-Fi. The Android app does check it.
- **A Nidus name is not proof of who someone is:** anybody can take a free name. That is why Nidus asks you to confirm the number when you add a
  contact by name. The contact link and the number do identify the person.
- **The LocalSend app without encryption** still works, but Nidus marks it «Sin cifrar» (not encrypted).
- **`SHA256SUMS` detects a damaged download.** It does not protect you if someone takes over the GitHub account, because they could change it too. The
  packages have no paid signature from Microsoft or Apple, which is why those systems show a warning.
- No independent company has audited the code.
