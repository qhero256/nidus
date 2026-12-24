#!/bin/sh
# Nidus · Linux & macOS: install, update or remove with one command · instalar, actualizar o quitar con una sola orden
#
#   curl -fsSL https://raw.githubusercontent.com/qhero256/nidus/main/install.sh | sh
#   curl -fsSL https://raw.githubusercontent.com/qhero256/nidus/main/install.sh | sh -s -- --remove
#
# No sudo. It downloads the latest release, checks its SHA-256 and copies it to one folder of your account.
# Sin sudo. Baja la última versión, comprueba su SHA-256 y la copia en una carpeta de tu cuenta.
# Everything lives inside main(), called on the last line: a download cut halfway runs nothing.
set -eu

main() {
  base=${NIDUS_ORIGEN:-https://github.com/qhero256/nidus/releases/latest/download}
  so=Linux; lanzador=Nidus.sh; destino="$HOME/.local/share/nidus-app"
  idioma=${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}
  case "$(uname -s)" in
    Linux) ;;
    Darwin) so=Mac; lanzador=Nidus.command; destino="$HOME/Library/Application Support/Nidus"
            idioma=$(defaults read -g AppleLocale 2>/dev/null || echo "$idioma") ;;
    *) fin "Este instalador es para Linux y macOS. En Windows usa install.ps1." "This installer is for Linux and macOS. On Windows use install.ps1." ;;
  esac
  quitar=""; si=""
  for a in "$@"; do
    case "$a" in
      --remove|--quitar|--desinstalar|--uninstall) quitar=1 ;;
      --yes|--si) si=1 ;;
      *) fin "No conozco «$a». Vale: --remove, --yes" "Unknown option: $a. Valid ones: --remove, --yes" ;;
    esac
  done
  [ "$(id -u)" != 0 ] || fin "Ejecútalo con tu usuario, sin sudo." "Run it as your own user, without sudo."

  if [ -n "$quitar" ]; then
    [ -f "$destino/$lanzador" ] || fin \
      "Nidus no está en $destino. Si usas la carpeta del ZIP, ábrela en una terminal y escribe: ./$lanzador --desinstalar" \
      "Nidus is not in $destino. If you use the ZIP folder, open a terminal in it and type: ./$lanzador --desinstalar"
    if [ -n "$si" ]; then
      bash "$destino/$lanzador" --desinstalar --si </dev/null
    else
      # The script itself arrives through standard input: the question is asked on the terminal
      (: </dev/tty) 2>/dev/null || fin "No hay terminal para preguntarte: añade --yes." "There is no terminal to ask you: add --yes."
      bash "$destino/$lanzador" --desinstalar </dev/tty
    fi
    return
  fi

  buscar_python
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  trap 'exit 1' HUP INT TERM
  decir "Descargando Nidus…" "Downloading Nidus…"
  bajar "Nidus-$so.zip"
  bajar SHA256SUMS
  "$py" -I - "$tmp" "Nidus-$so.zip" <<'FIN' || fin "La descarga no es la que publicó Qhero o llegó dañada. No se ha cambiado nada." "The download is damaged or is not the published one. Nothing was changed."
import hashlib, pathlib, sys, zipfile
tmp, nombre = pathlib.Path(sys.argv[1]), sys.argv[2]
sumas = dict(reversed(l.split()) for l in (tmp / "SHA256SUMS").read_text().splitlines() if l.strip())
if hashlib.sha256((tmp / nombre).read_bytes()).hexdigest() != sumas.get(nombre):
    sys.exit(1)
zipfile.ZipFile(tmp / nombre).extractall(tmp)
FIN
  "$py" -B "$tmp/Nidus-$so/nidus.py" --instalar "$destino" || exit 1
  if [ "$so" = Linux ] && [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    decir "Para abrirlo, desde tu escritorio: $destino/$lanzador" "To open it, from your desktop session: $destino/$lanzador"
  else
    bash "$destino/$lanzador" </dev/null
    decir "Nidus se está abriendo. La próxima vez, búscalo en tu menú de aplicaciones." "Nidus is opening. Next time, look for it in your applications menu."
  fi
  decir "Para quitarlo del todo, repite la orden con  | sh -s -- --remove" "To remove it completely, run the same command with  | sh -s -- --remove"
}

decir() { case "$idioma" in es*) echo "$1" ;; *) echo "$2" ;; esac; }
fin() { decir "$1" "$2" >&2; exit 1; }

bajar() {
  if command -v curl >/dev/null 2>&1; then
    if [ -n "${NIDUS_ORIGEN:-}" ]; then curl -fsSL "$base/$1" -o "$tmp/$1"      # for the tests
    else curl -fsSL --proto '=https' --tlsv1.2 "$base/$1" -o "$tmp/$1"; fi      # HTTPS only, redirects included
  else
    wget -q "$base/$1" -O "$tmp/$1"
  fi || fin "No se pudo descargar $1. Revisa tu conexión." "Could not download $1. Check your connection."
}

buscar_python() {
  # macOS ships an old Python without TLS 1.3 in /usr/bin: python.org or Homebrew are needed there
  for p in /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 \
           python3 python3.14 python3.13 python3.12 python3.11 python3.10; do
    py=$(command -v "$p" 2>/dev/null) || continue
    if [ "$so" = Mac ] && [ "$py" = /usr/bin/python3 ]; then continue; fi
    if "$py" -c 'import ssl, sys; sys.exit(not (sys.version_info >= (3, 10) and ssl.HAS_TLSv1_3))' 2>/dev/null; then return; fi
  done
  if [ "$so" = Mac ]; then
    open "https://www.python.org/downloads/macos/" 2>/dev/null || true
    fin "Falta Python 3.10 o más nuevo: instálalo desde la página que se acaba de abrir y repite la orden." \
        "Python 3.10 or newer is needed: install it from the page that just opened and run this again."
  fi
  orden="sudo apt install python3"
  if command -v dnf >/dev/null 2>&1; then orden="sudo dnf install python3"
  elif command -v pacman >/dev/null 2>&1; then orden="sudo pacman -S python"
  elif command -v zypper >/dev/null 2>&1; then orden="sudo zypper install python312"; fi
  fin "Falta Python 3.10 o más nuevo. Instálalo con «$orden» y repite la orden." "Python 3.10 or newer is needed. Install it with «$orden» and run this again."
}

main "$@"
