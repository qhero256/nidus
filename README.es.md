<div align="center">

### [🇬🇧 English](README.md) &nbsp;·&nbsp; 🇪🇸 Español


<img src="web/icono.svg" width="110" alt="Logo de Nidus">

# Nidus

### Tus archivos, a salvo. Una copia en vivo de tu PC en tu propia nube.

Copia en vivo en Google Drive, OneDrive, Dropbox, MEGA… · enviar archivos de PC a PC · chat privado · escritorio remoto · tu móvil

Hecho por **Qhero** · [qhero.net](https://qhero.net) · [Aviso legal](LEGAL.es.md)

[![Licencia: GPL-3.0](https://img.shields.io/badge/licencia-GPL--3.0-2ed573.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-22c7d6.svg)
![Linux, Windows y macOS](https://img.shields.io/badge/Linux%20·%20Windows%20·%20macOS-f5a524.svg)
![Sin cuentas ni anuncios](https://img.shields.io/badge/sin%20cuentas-sin%20anuncios-2ed573.svg)


<img src="docs/img/inicio.png" width="860" alt="Pantalla de inicio de Nidus: todo está protegido, con dos carpetas copiadas en vivo a la nube">

</div>

---

> [!NOTE]
> 🌍 Nidus habla **14 idiomas**: español, inglés, portugués, francés, italiano, turco, griego, árabe, persa, hindi, indonesio, filipino,
> japonés y chino. Usa el de tu PC; puedes elegir otro en **Ajustes → Idioma**. Los textos legales, los instaladores, esta
> página y las guías están en español y en inglés. ¿Algo suena mal en tu idioma? [Cuéntanoslo](https://qhero.net/contactanos/).

## 🤔 ¿Qué es Nidus?

Un disco puede fallar cualquier día. **Nidus guarda una copia de tus archivos en la nube que ya tienes** y la mantiene al día sola.

1. Eliges qué proteger: un disco entero, unas carpetas o unos pocos archivos.
2. Conectas tu nube: Google Drive, OneDrive, Dropbox, MEGA…
3. Ya está. Lo que cambies en tu PC se copia unos segundos después.

Y si borras algo sin querer, **Nidus no lo borra de tu nube**: lo pasa a una carpeta aparte, con la fecha, para que puedas recuperarlo.

También envía archivos directamente de un PC a otro, sin intermediarios, y tiene chat privado, escritorio remoto y acceso desde el móvil.

## 📥 Instalar Nidus (1 minuto)

Elige tu sistema. No hace falta la contraseña de administrador, y todo queda en **tu** cuenta.

### ⚡ Opción 1: una sola orden (sin descargar nada a mano)

**🐧 Linux y 🍎 macOS.** Abre una terminal, pega esta línea y pulsa <kbd>Intro</kbd>:

```bash
curl -fsSL https://raw.githubusercontent.com/qhero256/nidus/main/install.sh | sh
```

- En **Linux**, abre la terminal con <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>T</kbd> y pega con <kbd>Ctrl</kbd>+<kbd>Mayús</kbd>+<kbd>V</kbd>.
- En un **Mac**, pulsa <kbd>⌘</kbd>+<kbd>Espacio</kbd>, escribe `Terminal` y pulsa <kbd>Intro</kbd>. Pega con <kbd>⌘</kbd>+<kbd>V</kbd>.

**🪟 Windows 10 y 11.** Pulsa <kbd>Inicio</kbd>, escribe `PowerShell`, ábrelo, pega esta línea y pulsa <kbd>Intro</kbd>:

```powershell
irm https://raw.githubusercontent.com/qhero256/nidus/main/install.ps1 | iex
```

Al terminar, Nidus se abre. 🎉 Desde entonces lo tienes en el menú de aplicaciones (en un Mac, en *Aplicaciones*, dentro de tu carpeta personal).
**Para actualizarlo, repite la misma línea:** tus nubes y tus ajustes siguen ahí.

> [!TIP]
> ¿Prefieres leer un script antes de ejecutarlo? Abre [install.sh](install.sh) o [install.ps1](install.ps1): son cortos. Bajan la última
> versión de esta página, comprueban su huella SHA-256 y la copian en una carpeta.

### 📦 Opción 2: descargar el ZIP

| Tu sistema | 1. Descarga | 2. Descomprime | 3. Doble clic |
|---|---|---|---|
| 🪟 **Windows** | [**⬇ Nidus-Windows.zip**](https://github.com/qhero256/nidus/releases/latest/download/Nidus-Windows.zip) | Clic derecho → **Extraer todo** | `Nidus.bat` |
| 🐧 **Linux** | [**⬇ Nidus-Linux.zip**](https://github.com/qhero256/nidus/releases/latest/download/Nidus-Linux.zip) | Clic derecho → **Extraer aquí** | `Nidus.sh` (elige **Ejecutar**) |
| 🍎 **macOS** | [**⬇ Nidus-Mac.zip**](https://github.com/qhero256/nidus/releases/latest/download/Nidus-Mac.zip) | Doble clic | `Nidus.command` |
| 🤖 **Android** | 🔜 **Muy pronto** en Google Play | | |
| 📱 **iPhone y iPad** | 🔜 **Muy pronto** en App Store | | |

Pon la carpeta donde quieras, incluso en un pendrive, y no la borres: Nidus vive ahí.

> [!NOTE]
> La primera vez, tu sistema puede avisarte, porque Nidus no viene de su tienda:
> - **Windows** («Windows protegió su PC»): **Más información → Ejecutar de todas formas**.
> - **macOS:** abre **Ajustes del Sistema → Privacidad y seguridad**, baja y pulsa **Abrir igualmente**. En macOS 14 o anterior también vale
>   clic derecho en `Nidus.command` → **Abrir**.
> - **Linux:** si al hacer doble clic solo ves texto, abre una terminal en esa carpeta y escribe `./Nidus.sh`.

**¿Hace falta algo más?** Python 3.10 o más nuevo. Casi todos los Linux lo traen, y en Windows lo instala Nidus. En un Mac, descárgalo de
[python.org](https://www.python.org/downloads/macos/) (el que trae macOS es más antiguo).

## 🖱️ Cómo se usa

**1. Conecta tu nube.** Abre **Nubes**, elige la tuya y entra con tu cuenta en su propia página.

<img src="docs/img/nubes.png" width="860" alt="La pantalla de nubes, con el espacio libre de cada una">

**2. Elige qué proteger.** En **Inicio**, pulsa **+ Proteger discos, carpetas o archivos**. Antes de empezar, Nidus te dice cuánto va a
subir y si cabe.

**3. Olvídate.** Nidus arranca con tu PC (puedes quitarlo en **Ajustes**) y se queda como un icono junto al reloj.

**¿Necesitas recuperar algo?** Abre **Recuperar**: busca un archivo, una versión anterior o algo que borraste, o trae todo a un PC nuevo.

### 📤 Enviar archivos de PC a PC

<img src="docs/img/enviar.png" width="860" alt="La pantalla de enviar, con los equipos encontrados en la red">

- **En la misma casa u oficina:** Nidus encuentra solo a los demás equipos. También funciona con la app [LocalSend](https://localsend.org).
- **Por internet:** dale a la otra persona tu usuario completo, algo como `@ana#ybndrfg8`, o tu enlace. Los archivos van cifrados y directos entre los dos PC.
- Lo que llega por internet nunca entra sin tu permiso: Nidus siempre pregunta antes.

### 💬 Y además

| | Qué | Cómo funciona |
|---|---|---|
| 💬 | **Chat** | Mensajes y archivos entre dos PC con Nidus, por tu red, por internet o por Bluetooth, cifrados de extremo a extremo. Sin registrarte: tienes un usuario como `@ana#ybndrfg8`, y nadie más puede tener su código |
| 🖥️ | **Escritorio remoto** | Ver y manejar otro PC tuyo. Está apagado hasta que lo enciendes, y pide clave y permiso |
| 📱 | **Tu móvil** | Las apps de Android y iPhone llegan **muy pronto** a las tiendas. Mientras tanto, vincula tu teléfono con un código QR: mira la [guía del móvil](docs/MOVIL.md) |

## ❌ Quitar Nidus del todo

¿Quieres quitarlo como si nunca se hubiera instalado? Hazlo de la misma forma en que lo instalaste.

**🐧 Linux y 🍎 macOS, instalado con una orden:**

```bash
curl -fsSL https://raw.githubusercontent.com/qhero256/nidus/main/install.sh | sh -s -- --remove
```

**🪟 Windows, instalado con una orden:** **Inicio → Configuración → Aplicaciones → Aplicaciones instaladas → Nidus → Desinstalar**. O en PowerShell:

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/qhero256/nidus/main/install.ps1))) -Remove
```

**📦 Instalado con el ZIP:** abre la carpeta de Nidus y:

| Tu sistema | Haz esto |
|---|---|
| 🪟 **Windows** | Doble clic en `Desinstalar.bat` |
| 🍎 **macOS** | Doble clic en `Desinstalar.command` |
| 🐧 **Linux** | Abre una terminal en esa carpeta y escribe `./Nidus.sh --desinstalar` |

Cuando pregunte, escribe <kbd>s</kbd> y pulsa <kbd>Intro</kbd>. Nidus se cierra y quita **el programa, sus ajustes, sus claves, las nubes que
conectaste en él, su entrada del menú, su arranque automático y su propia carpeta**. Si instaló Python en tu Windows, ofrece quitarlo también.

**Lo que se queda, porque es tuyo:** tus archivos, todo lo que ya está en tu nube y lo que recibiste de otras personas. Si usaste una *nube
cifrada*, su clave queda guardada en tu carpeta personal: sin ella nadie puede abrir esos archivos, ni siquiera tú.

<details>
<summary><b>¿De verdad no queda ningún rastro?</b></summary>

En tu PC no queda nada de lo que creó Nidus. Hay tres cosas pequeñas que son de otros programas, y por eso no las toca:

- **Tu navegador:** si la ventana de Nidus se abrió con Edge o Chrome, el historial puede guardar la dirección `127.0.0.1:8766`.
- **El cortafuegos de Windows:** si permitiste a Python usar tu red cuando lo preguntó, esa regla puede seguir ahí.
- **Tu cuenta de la nube:** Google, Microsoft y las demás guardan una lista de aplicaciones autorizadas. Ahí puedes quitar **rclone** (el motor
  que usa Nidus).

El ZIP que descargaste, si aún lo tienes, bórralo tú.
</details>

## ✅ Lo que puede hacer y ❌ lo que no

Una lista sincera, para que sepas qué esperar.

**✅ Puede:**

- Copiar en vivo discos enteros, carpetas o archivos sueltos, y revisarlos todos cada día.
- Usar Google Drive, OneDrive, Dropbox, Box, pCloud, Yandex Disk, MEGA, Proton Drive, Koofr, Nextcloud, FTP, SFTP, una carpeta de red y decenas
  de servicios más con [rclone](https://rclone.org).
- Unir varias nubes en una grande, o añadir una nube cifrada en la que ni el proveedor puede leer tus archivos.
- Seguir aunque un archivo esté dañado, en uso o bloqueado: copia el resto, omite lo que no se puede copiar de ninguna manera y te dice la razón.
- Pausarse solo si se desconecta un disco o se va internet, avisarte sin tocar tu nube, y seguir cuando vuelve.

**⚠️ Puede, con límites:**

- **Tu nube se va llenando.** Nidus nunca borra nada en ella, así que las versiones antiguas se acumulan. Si se llena,
  la copia se pausa, te avisa y espera: puedes comprar más espacio, añadir otra nube (sin volver a subir nada) o borrar versiones antiguas.
- **En tu nube los archivos no van cifrados,** salvo que uses una *nube cifrada*. Elígela al principio: cambiar después obliga a subir todo otra vez.
- **El escritorio remoto** en Linux necesita una sesión X11 (no Wayland). En Windows no puede manejar las ventanas de permiso de administrador.
- **Desde fuera de casa,** el móvil necesita una VPN. Enviar archivos y chatear entre dos PC sí funciona por internet.
- **Enviar por internet** en Windows necesita un PC con Intel o AMD (no ARM).

**❌ No puede:**

- Sustituir a una segunda copia de lo más importante. Ninguna copia es infalible: comprueba de vez en cuando que puedes recuperar tus archivos.
- Recuperar archivos que perdiste antes de instalarlo.
- Hacer grupos de chat ni videollamadas.

**🧪 Qué está probado:** se desarrolla y se usa en **Linux Mint 22.3**. Con cada versión, todas las pruebas, y también instalarlo, abrirlo y quitarlo,
se ejecutan en **Ubuntu, Windows y macOS** en los servidores de GitHub. **Todavía sin probar:** teléfonos físicos (solo emuladores, con Android 10, 13,
15 y 16, y un iPhone simulado), Bluetooth entre dos PC, y el escritorio remoto en Windows y macOS. Si lo pruebas, cuéntalo en un *Issue*.

## ❓ Preguntas

<details>
<summary><b>¿Qhero ve mis archivos?</b></summary>

No. Qhero no tiene servidores. Tus copias van directas de tu PC a tu propia nube, y lo que envías va directo al otro PC. Nidus no tiene cuentas
ni estadísticas de uso, y en el PC no lleva anuncios.
</details>

<details>
<summary><b>¿Es gratis?</b></summary>

Sí, del todo. Es software libre con licencia GPL-3.0. Solo pagas tu nube, si necesitas más espacio del que da gratis. Si Nidus te ayuda, puedes
apoyarlo con una donación (el botón ❤️).
</details>

<details>
<summary><b>¿Hará lento mi PC?</b></summary>

Está hecho para que no: trabaja con prioridad baja y solo copia lo que cambia. La primera copia es la larga, porque sube todo. Puedes pausarla
cuando quieras o limitar su velocidad en **Ajustes**.
</details>

<details>
<summary><b>¿Qué pasa si apago el PC a medias?</b></summary>

No se pierde nada. Al encenderlo, Nidus busca lo que cambió y sigue.
</details>

<details>
<summary><b>¿Cómo recupero todo en un PC nuevo?</b></summary>

Instala Nidus en el PC nuevo, conecta la misma nube y pulsa **Traer mis archivos de la nube** en **Inicio**. Al acabar, la copia en vivo
sigue desde ahí, sin volver a subirlo todo.
</details>

<details>
<summary><b>Windows dice que no conoce el programa. ¿Es un virus?</b></summary>

No. Windows muestra ese aviso con cualquier programa que no lleve una firma de pago. Todo el código está aquí, y puedes comparar tu descarga con
[SHA256SUMS](https://github.com/qhero256/nidus/releases/latest/download/SHA256SUMS).
</details>

<details>
<summary><b>Algo no funciona. ¿Qué hago?</b></summary>

Abre **Actividad** en Nidus: dice qué falló. Después abre un *Issue* en esta página con ese texto, tu sistema y lo que estabas haciendo. Quita antes
los nombres o carpetas que no quieras hacer públicos.
</details>

## 🔒 Seguridad

- **Solo tu ventana maneja Nidus.** Su página solo contesta dentro de tu PC y pide una llave al azar, así que ninguna web puede usarla.
- **Cifrado de PC a PC.** Los archivos, el chat y el escritorio remoto entre dos Nidus van cifrados, y cada PC demuestra quién es.
- **Apagado hasta que lo enciendes:** el escritorio remoto, el acceso del móvil y el envío por internet.
- **Descargas comprobadas.** rclone, dumbpipe, Python y las bibliotecas tienen versión y huella fijas; si no coinciden, Nidus no las usa.
- **Tus claves nunca se suben,** aunque protejas la carpeta donde están.

La huella te protege de una descarga dañada, no de alguien que se adueñe de esta página. Más detalles, y cómo avisar en privado de un problema:
[SECURITY.es.md](SECURITY.es.md).

## 🧑‍💻 Para curiosos

```mermaid
flowchart LR
    PC["🖥️ Tus archivos"] -->|en vivo| N["Nidus"]
    N -->|rclone| M["☁️ Datos PC<br>(espejo)"]
    N -->|lo borrado y las versiones| R["☁️ Respaldo PC<br>(con la fecha)"]
    N <-->|LocalSend, misma red| O["🖥️ Otro PC"]
    N <-->|iroh / dumbpipe, internet| O
    N <-->|HTTPS, misma red| T["📱 Tu móvil"]
```

<details>
<summary><b>Órdenes, carpetas y cómo construirlo</b></summary>

| Dónde | Linux | Windows | macOS |
|---|---|---|---|
| Nidus (instalado con una orden) | `~/.local/share/nidus-app` | `%LOCALAPPDATA%\Programs\Nidus` | `~/Library/Application Support/Nidus` |
| Tus ajustes, contactos y chat | `datos/`, dentro de esa carpeta | igual | igual |

- **Escrito en Python** con la biblioteca estándar. pystray, Pillow y watchdog son opcionales; Nidus los descarga la primera vez.
- **Desde el código:** `git clone https://github.com/qhero256/nidus && cd nidus && python3 nidus.py`
- **Pruebas:** `cd tests && python3 -m unittest test_nidus`
- **Paquetes:** `python3 herramientas/empaquetar.py` crea los tres ZIP en `dist/`.
- **App de Android:** Java sin Gradle; `python3 herramientas/apk.py` la construye con el SDK de Android y tu propia clave.
- El código y sus comentarios están en español.

</details>

## ❤️ Apoya el proyecto

Nidus es gratis y en el PC no lleva anuncios (las apps de Google Play y App Store sí llevarán alguno). Si algún día salvó tus archivos, puedes ayudar con el botón **Apoyar a Qhero**, contándoselo a alguien o
dejando una ⭐ aquí.

## 🙏 Créditos

Nidus se apoya en el trabajo de otros: [rclone](https://rclone.org) (las nubes), [LocalSend](https://localsend.org) (su protocolo para la red
local), [iroh](https://iroh.computer) y [dumbpipe](https://github.com/n0-computer/dumbpipe) (las conexiones directas),
[pkarr](https://github.com/pubky/pkarr) (el directorio), [pystray](https://github.com/moses-palmer/pystray), [Pillow](https://python-pillow.org)
y [watchdog](https://github.com/gorakhargosh/watchdog). Sus licencias están en [web/licencias.txt](web/licencias.txt).

## 📄 Licencia

[GPL-3.0-or-later](LICENSE) · Copyright © 2026 Qhero ([qhero.net](https://qhero.net)). Puedes usarlo, compartirlo y cambiarlo; conserva la autoría
y di qué cambiaste. Detalles en el [aviso legal](LEGAL.es.md).
