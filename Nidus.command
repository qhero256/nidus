#!/usr/bin/env bash
# Nidus · lanzador para macOS. Doble clic en Finder. Para quitarlo del todo: Desinstalar.command
cd "$(dirname "$0")" || exit 1
# El Python que trae macOS (/usr/bin) es antiguo y sin TLS 1.3: se busca uno de python.org o de Homebrew.
PY=""
for p in /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 "$(command -v python3)"; do
  [ -x "$p" ] && [ "$p" != /usr/bin/python3 ] || continue
  if "$p" -c 'import ssl, sys; sys.exit(not (sys.version_info >= (3, 10) and ssl.HAS_TLSv1_3))' 2>/dev/null; then PY="$p"; break; fi
done
if [ -z "$PY" ]; then
  echo "Nidus necesita Python 3.10 o más nuevo: instálalo desde python.org y vuelve a abrir Nidus."
  open "https://www.python.org/downloads/macos/"; exit 1
fi
case "${1:-}" in --desinstalar|--uninstall|--cerrar|--instalar) exec "$PY" -B nidus.py "$@" ;; esac
"$PY" nidus.py --preparar
nohup "$PY" nidus.py "$@" >/dev/null 2>&1 &
