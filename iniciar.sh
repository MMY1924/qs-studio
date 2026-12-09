#!/usr/bin/env bash
# iniciar.sh — Linux/macOS: UN comando para todo. Busca Python 3.9+, prepara .venv y dependencias (la primera vez) y abre QS Studio.
#   bash iniciar.sh                 → abre QS Studio en el navegador
#   bash iniciar.sh traer …         → cualquier subcomando de qs.py (traer, validar, enviar --si, …)
cd "$(dirname "${BASH_SOURCE[0]}")" || exit 1
PY=""
for c in python3 python python3.13 python3.12 python3.11 python3.10 python3.9; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then PY=$c; break; fi
done
if [ -z "$PY" ]; then
  echo "No se encontró Python 3.9 o superior. Instálalo y vuelve a ejecutar: bash iniciar.sh"
  case "$(uname -s)" in
    Darwin) echo "  macOS:          brew install python   (o https://www.python.org/downloads/)";;
    *)      echo "  Debian/Ubuntu:  sudo apt install python3 python3-venv"
            echo "  Fedora/RHEL:    sudo dnf install python3 python3-pip"
            echo "  Arch/Omarchy:   sudo pacman -S python python-pip";;
  esac
  exit 1
fi
exec "$PY" iniciar.py "$@"
