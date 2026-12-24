# Legal notice

🇬🇧 **English** · 🇪🇸 [Español](LEGAL.es.md)

**Nidus is made by Qhero · [qhero.net](https://qhero.net)**

Copyright © 2026 Qhero.

## 1. License

Nidus is free software: you can use it, share it and change it under the terms of the [GNU General Public License](LICENSE), version 3 or (at your
option) any later version (GPL-3.0-or-later).

Additional terms, as section 7 of that license allows:

- **Credit (7b).** Every copy and every changed version keeps the copyright notices and the line «Nidus, de Qhero (qhero.net)», in the source code
  and wherever the program shows its legal notice.
- **Origin (7c).** A changed version must say clearly that it was changed, and must not pass itself off as the original.
- **Name (7e).** The license covers the code. It does not give permission to use the names or icons of Nidus and Qhero as the brand of another
  product.
- **Additional permission for the mobile apps.** The Android and iPhone apps may be linked with Google's libraries for showing ads and asking for
  consent (the Google Mobile Ads SDK and the User Messaging Platform), and the result may be conveyed through Google Play and the App Store under the
  terms of those stores. The rest of the code stays under the GPL.

The programs by other authors that Nidus uses have their own licenses, and this notice does not change or limit them. They are listed in
[web/licencias.txt](web/licencias.txt).

## 2. No warranty

Nidus is provided «as is», **without warranty of any kind**. No backup is infallible: check from time to time that you can recover your files, and
keep what matters most in more than one place. As far as the law allows, Qhero is not liable for lost files, interruptions, the cost of your
connection or your cloud, or any other damage that comes from using the application (sections 15 to 17 of the license). Nothing here takes away
rights that the law of your country gives you as a consumer.

## 3. What you do with it is your responsibility

- Only copy, send and share files that you have the right to use.
- Harassing, deceiving or spying on people, and spreading harmful programs, is illegal, also with Nidus, and whoever does it answers for it.
- If you are a minor, use it with permission from your parent or guardian.

## 4. Remote desktop

Only connect to computers that are yours, or with their owner's permission. Entering someone else's computer without permission is a crime in most
countries.

**Qhero will never call or write to you to ask for your key or to enter your PC.** If someone does it in Qhero's name, it is a scam: say no and
close the connection.

## 5. Privacy

Nidus does not ask you to sign up, does not measure what you do and sends nothing to Qhero. It has no ads on the PC; on the phone, only the Google
Play and App Store apps have them (see «Ads in the store apps»). Qhero has no servers that your files or messages pass through, so it cannot see,
keep, recover or delete them.

**What is kept on your PC,** in the `datos` folder: your settings, your contacts, your keys and your chat conversations. Nidus does not encrypt
them: anyone who can open your files on that PC can read them. rclone keeps the keys of your clouds in its own configuration file.

**What leaves your PC:**

- Your copies go to the cloud you connect. Nidus does not encrypt them before uploading, unless you use an «encrypted cloud»: they are stored under
  the terms and privacy policy of that service.
- On your local network, Nidus announces the name of this PC so that others can find it. Between two Nidus, everything travels encrypted: files, chat
  and remote desktop. The only things that travel unencrypted are files you send to another application that does not use encryption (Nidus marks it
  «Sin cifrar») and files you share over FTP: do that only on networks you trust.
- If you turn on «Por internet» (over the internet), your Nidus username (the code and, if you choose one, the name) and your connection code are published in a public
  directory, and other people can look them up. Files, messages and the desktop are encrypted all the way to the other computer. When there is no
  direct path, the data goes, encrypted, through third-party relay servers, which cannot read it.
- The person you connect with can see the internet address (IP) of your connection.
- To work, Nidus downloads programs from rclone.org, github.com, pypi.org and, on Windows, python.org. Those sites see your IP address, as with any
  download.

## 6. Ads in the store apps

Nidus on the PC, the Android app that your own PC gives you and the web page for phones have no ads. The Google Play and App Store apps do: they are
free and show ads from Google AdMob, a banner on some screens and, now and then, a full-screen one.

- To show and measure them, Google receives from your phone its IP address (which can give away your approximate area), data about the device and the
  app, which ads you see or tap and, on Android, the advertising identifier. Google explains it in
  [How Google uses information from sites or apps that use our services](https://policies.google.com/technologies/partner-sites).
- Google receives nothing from Nidus: not your files, not your messages, and not the name, address or key of your PC.
- Where the law requires it, the app asks you before requesting the first ad. You can change your choice in «Ajustes» (settings), «Este móvil» (this
  phone).
- On iPhone, the app does not ask for permission to track you and does not use Apple's advertising identifier. On Android you can delete yours in the
  phone's settings, under «Google», «Ads».

## 7. Donations

Donations are voluntary. They do not buy anything, unlock features or give a right to support. PayPal, Binance or the network of the cryptocurrency
handles the payment, under its own terms: Nidus does not see your payment details.

## 8. Trademarks

Google Drive, OneDrive, Dropbox, MEGA, LocalSend, rclone, PayPal, Binance, Windows, macOS, Android and the other names belong to their owners. They
are only mentioned to say what Nidus works with. Nidus is independent: none of them sponsors or endorses it.

## 9. Changes and contact

This notice may change with a new version; the one that comes with the version you use is the one that applies. If you think something in Nidus
infringes your rights, say what it is and where, and it will be reviewed: [contact page of qhero.net](https://qhero.net/contactanos/) or
[GitHub](https://github.com/qhero256/nidus/issues). For security problems, see [SECURITY.md](SECURITY.md).

If the two language versions of this notice differ, the Spanish one is the reference. For the license, the original text in [LICENSE](LICENSE) is
the only valid one.
