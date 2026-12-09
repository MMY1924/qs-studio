#!/usr/bin/env python3
"""iniciar.py — arranque en Linux, macOS o Windows, sin Docker. En CADA arranque revisa el entorno y repara lo que falte:

    python iniciar.py              (Windows: py iniciar.py)   → revisa, pide la sesión de AWS y abre QS Studio
    python iniciar.py revisar      → solo revisa y repara el entorno (no pide credenciales)
    python iniciar.py <subcomando> → cualquier subcomando de qs.py (perfil, traer, enviar, rollback, …)

Qué revisa, en orden (si algo no se puede reparar solo, dice exactamente qué instalar en ese sistema):
  1. Python 3.9 o superior.
  2. Archivos del framework completos (app/, web/, qs.py).
  3. Carpeta con permiso de escritura (config.json y registros/).
  4. Entorno virtual .venv: existe y funciona (si se movió la carpeta o se actualizó Python, se recrea).
  5. Cada paquete de requirements.txt instalado y con la versión pedida (si no, pip lo instala o actualiza).
  6. boto3 se importa y trae el modelo de QuickSight con todas las operaciones que usa el framework.
No toca el Python del sistema: todo se instala dentro de .venv. Si todo está bien no usa internet.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import venv

RAIZ = os.path.dirname(os.path.abspath(__file__))
VENV = os.path.join(RAIZ, ".venv")
PY = os.path.join(VENV, "Scripts", "python.exe") if os.name == "nt" else os.path.join(VENV, "bin", "python")
REQ = os.path.join(RAIZ, "requirements.txt")
ARCHIVOS = ["qs.py", "requirements.txt", "app/variables.py", "app/aws.py", "app/credenciales.py", "app/validar.py",
            "app/operaciones.py", "app/registro.py", "app/resumen.py", "app/servidor.py",
            "web/index.html", "web/app.js", "web/estilo.css"]
OPERACIONES = ["DescribeAnalysisDefinition", "DescribeDashboardDefinition", "UpdateAnalysis", "UpdateDashboard",
               "UpdateDashboardPublishedVersion", "DescribeAnalysis", "DescribeDashboard", "ListAnalyses", "ListDashboards"]

# Se ejecuta DENTRO de .venv: compara requirements.txt con lo instalado y prueba boto3 y el modelo de QuickSight.
REVISION = r'''
import json, re, sys
from importlib import metadata
def num(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])
faltan, viejos, ok = [], [], []
for linea in open(sys.argv[1], encoding="utf-8"):
    linea = linea.split("#")[0].strip()
    if not linea:
        continue
    m = re.match(r"([A-Za-z0-9_.\-]+)\s*(?:>=\s*([\d.]+))?", linea)
    nombre, minimo = m.group(1), m.group(2)
    try:
        v = metadata.version(nombre)
    except metadata.PackageNotFoundError:
        faltan.append(nombre)
        continue
    (viejos if minimo and num(v) < num(minimo) else ok).append(f"{nombre} {v}")
modelo = ""
if not faltan and not viejos:
    try:
        import botocore.session
        ops = set(botocore.session.get_session().get_service_model("quicksight").operation_names)
        sin = [o for o in sys.argv[2].split(",") if o not in ops]
        modelo = "faltan operaciones: " + ", ".join(sin) if sin else "ok"
    except Exception as e:
        modelo = f"error al cargar boto3: {e}"
print(json.dumps({"faltan": faltan, "viejos": viejos, "ok": ok, "modelo": modelo}))
'''


def linea(ok, texto):
    print(f"  [{'ok' if ok else '..'}] {texto}")


def detener(texto):
    print(f"\nNo se puede arrancar: {texto}")
    sys.exit(1)


def sistema():
    return "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "linux"


def ayuda_venv():
    s = sistema()
    if s == "linux":
        v = f"{sys.version_info.major}.{sys.version_info.minor}"
        return ("a este Python le falta el módulo venv/ensurepip. Instálalo y repite:\n"
                f"    Debian/Ubuntu:  sudo apt install python3-venv   (o python{v}-venv)\n"
                "    Fedora/RHEL:    sudo dnf install python3-pip\n"
                "    Arch/Omarchy:   sudo pacman -S python python-pip")
    if s == "macos":
        return "el Python de este Mac no trae venv: instala Python desde https://www.python.org/downloads/ (o brew install python) y repite."
    return "reinstala Python desde https://www.python.org/downloads/ marcando «pip» y «Add python.exe to PATH», y repite."


def venv_funciona():
    if not os.path.exists(PY):
        return False
    try:
        r = subprocess.run([PY, "-c", "import sys, pip; print(sys.version_info[:2] >= (3, 9))"], capture_output=True, text=True, timeout=60)
        return r.returncode == 0 and r.stdout.strip() == "True"
    except (OSError, subprocess.TimeoutExpired):
        return False


def crear_venv():
    shutil.rmtree(VENV, ignore_errors=True)
    try:
        venv.EnvBuilder(with_pip=True, clear=True).create(VENV)
    except Exception as e:  # noqa: BLE001 — p. ej. Debian/Ubuntu sin python3-venv: falla ensurepip
        shutil.rmtree(VENV, ignore_errors=True)
        detener(f"no se pudo crear el entorno virtual ({e}).\n  Causa más común: {ayuda_venv()}")
    if not venv_funciona():
        shutil.rmtree(VENV, ignore_errors=True)
        detener(f"el entorno virtual quedó sin pip: {ayuda_venv()}")


def revisar_paquetes():
    """Estado de los paquetes dentro de .venv, o None si ni siquiera se pudo revisar."""
    try:
        r = subprocess.run([PY, "-c", REVISION, REQ, ",".join(OPERACIONES)], capture_output=True, text=True, timeout=120)
        return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else None
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def instalar():
    print("       instalando requirements.txt dentro de .venv …")
    r = subprocess.run([PY, "-m", "pip", "install", "--disable-pip-version-check", "-q", "--upgrade", "-r", REQ],
                       capture_output=True, text=True)
    if r.returncode:
        salida = (r.stderr or r.stdout or "").strip()
        red = re.search(r"connection|proxy|timed out|resolve|ssl|certificate|network", salida, re.I)
        pista = ("no hay conexión a internet o hay un proxy: conéctate, o define HTTPS_PROXY=http://usuario:clave@proxy:puerto, y repite"
                 if red else "lee el mensaje de pip de arriba")
        detener(f"pip no pudo instalar las dependencias.\n  {salida.splitlines()[-1] if salida else ''}\n  Pista: {pista}.")


def revisar():
    print("Revisando el entorno de QS Studio …")
    if sys.version_info < (3, 9):
        detener(f"hace falta Python 3.9 o superior (este es {sys.version.split()[0]}). Descárgalo de https://www.python.org/downloads/")
    linea(True, f"Python {sys.version.split()[0]} · {sistema()}")

    faltan = [a for a in ARCHIVOS if not os.path.isfile(os.path.join(RAIZ, *a.split("/")))]
    if faltan:
        detener("faltan archivos del framework: " + ", ".join(faltan) + ". Copia la carpeta qs_studio completa.")
    linea(True, "archivos del framework completos")

    try:
        prueba = os.path.join(RAIZ, ".prueba_escritura")
        with open(prueba, "w") as f:
            f.write("ok")
        os.remove(prueba)
    except OSError:
        detener(f"no hay permiso de escritura en {RAIZ}. Copia la carpeta a un lugar tuyo (p. ej. Documentos) y repite.")
    linea(True, "carpeta con permiso de escritura")

    if venv_funciona():
        linea(True, "entorno virtual .venv")
    else:
        linea(False, "entorno virtual .venv ausente o roto (primera vez, carpeta movida o Python actualizado): creándolo …")
        crear_venv()
        linea(True, "entorno virtual .venv creado")

    estado = revisar_paquetes()
    if estado is None:
        linea(False, "no se pudieron revisar los paquetes: se recrea el entorno …")
        crear_venv()
        estado = revisar_paquetes() or {"faltan": ["todos"], "viejos": [], "ok": [], "modelo": ""}
    if estado["faltan"] or estado["viejos"] or estado["modelo"] != "ok":
        motivo = ("faltan " + ", ".join(estado["faltan"]) if estado["faltan"] else
                  "versión vieja: " + ", ".join(estado["viejos"]) if estado["viejos"] else estado["modelo"])
        linea(False, f"paquetes: {motivo}")
        instalar()
        estado = revisar_paquetes()
        if not estado or estado["faltan"] or estado["viejos"] or estado["modelo"] != "ok":
            detener(f"las dependencias siguen sin quedar bien ({estado}). Borra la carpeta .venv y repite.")
    linea(True, "paquetes: " + ", ".join(estado["ok"]))
    linea(True, f"API de QuickSight con las {len(OPERACIONES)} operaciones que usa el framework")
    print()


def main():
    args = sys.argv[1:]
    revisar()
    if args[:1] == ["revisar"]:
        print("Entorno listo.")
        return
    try:
        sys.exit(subprocess.call([PY, os.path.join(RAIZ, "qs.py"), *args]))
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
