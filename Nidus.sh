#!/usr/bin/env bash
# Nidus · lanzador para Linux. Doble clic, o: ./Nidus.sh · Para quitarlo del todo: ./Nidus.sh --desinstalar
cd "$(dirname "$(readlink -f "$0")")" || exit 1
PY=""
for p in python3 python3.14 python3.13 python3.12 python3.11 python3.10; do
  if "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then PY=$(command -v "$p"); break; fi
done
if [ -z "$PY" ]; then
  notify-send "Nidus" "Necesita Python 3.10 o más nuevo: sudo apt install python3" 2>/dev/null
  echo "Nidus necesita Python 3.10 o más nuevo: sudo apt install python3"; exit 1
fi
case "${1:-}" in --desinstalar|--uninstall|--cerrar|--instalar) exec "$PY" -B nidus.py "$@" ;; esac
"$PY" nidus.py --preparar
nohup "$PY" nidus.py "$@" >/dev/null 2>&1 &
