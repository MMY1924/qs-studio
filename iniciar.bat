@echo off
rem iniciar.bat - Windows: UN comando para todo. Busca Python 3.9+, prepara .venv y dependencias y abre QS Studio.
rem   iniciar.bat                = abre QS Studio en el navegador
rem   iniciar.bat traer ...      = cualquier subcomando de qs.py (traer, validar, enviar --si, ...)
cd /d "%~dp0"
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul && set "PY=python"
if not defined PY (
  echo No se encontro Python 3.9 o superior. Instalalo y vuelve a ejecutar iniciar.bat
  echo   Opcion 1 ^(terminal^):  winget install -e --id Python.Python.3.12
  echo   Opcion 2: https://www.python.org/downloads/  marcando "Add python.exe to PATH"
  echo   Despues cierra y abre de nuevo la terminal.
  pause
  exit /b 1
)
%PY% iniciar.py %*
