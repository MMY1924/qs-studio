"""credenciales.py — lee las credenciales pegadas del portal de AWS (en cualquier formato), las verifica con STS y,
si se pide, las guarda como perfil en ~/.aws sin necesitar AWS CLI. Nunca imprime ni registra los valores.

Formatos aceptados (se pueden pegar enteros o línea por línea):
  export AWS_ACCESS_KEY_ID="…"            (macOS / Linux)
  set AWS_ACCESS_KEY_ID=…                  (Windows cmd)
  $Env:AWS_ACCESS_KEY_ID="…"               (PowerShell)
  [123456789012_Rol] aws_access_key_id=…   (bloque del archivo credentials)
  {"AccessKeyId": "…", "SecretAccessKey": "…", "SessionToken": "…"}   (JSON de STS o del portal)
  los tres valores solos, en orden: access key, secret key, session token
"""
import configparser
import os
import re
import shutil

import boto3
from botocore.exceptions import BotoCoreError, ClientError

CAMPOS = {
    "access_key": r"aws_access_key_id|access_?key_?id",
    "secret_key": r"aws_secret_access_key|secret_?access_?key",
    "session_token": r"aws_session_token|session_?token",
    "region": r"aws_default_region|aws_region|region",
}
VALOR = r"""["']?\s*[:=]\s*["']?([^"'\s,;]+)"""


def leer(texto, previas=None):
    """Extrae los campos del texto. `previas` permite completar en varias pegadas. Devuelve un dict nuevo."""
    c = dict(previas or {})
    hallado = False
    for campo, nombres in CAMPOS.items():
        m = re.search(rf"(?i)(?:\$env:)?\b(?:{nombres})\b{VALOR}", texto)
        if m:
            c[campo], hallado = m.group(1), True
    if not hallado:                       # valores solos, en el orden de las preguntas
        for linea in texto.splitlines():
            v = linea.strip().strip("\"'")
            if not v or v.startswith("["):
                continue
            for campo in ("access_key", "secret_key", "session_token"):
                if not c.get(campo):
                    c[campo] = v
                    break
    return c


def faltan(c):
    """Campos que faltan. El session token es obligatorio para claves temporales (ASIA…), no para claves fijas (AKIA…)."""
    f = [k for k in ("access_key", "secret_key") if not c.get(k)]
    if c.get("access_key", "").startswith("ASIA") and not c.get("session_token"):
        f.append("session_token")
    return f


def verificar(c, region="us-east-1"):
    """STS GetCallerIdentity con las credenciales. Devuelve {cuenta, arn, rol} o lanza ValueError con un mensaje claro."""
    try:
        s = boto3.Session(aws_access_key_id=c["access_key"], aws_secret_access_key=c["secret_key"],
                          aws_session_token=c.get("session_token") or None, region_name=c.get("region") or region)
        r = s.client("sts").get_caller_identity()
    except ClientError as e:
        codigo = e.response.get("Error", {}).get("Code", "")
        if "Expired" in codigo:
            raise ValueError("Las credenciales ya vencieron: copia unas nuevas del portal de AWS.")
        raise ValueError(f"AWS rechazó las credenciales ({codigo}). Revisa que estén completas y sin espacios.")
    except BotoCoreError as e:
        raise ValueError(f"No se pudo verificar: {e}")
    return {"cuenta": r["Account"], "arn": r["Arn"], "rol": r["Arn"].split("/")[1] if "/" in r["Arn"] else r["Arn"]}


def _archivo(var, nombre):
    return os.environ.get(var) or os.path.join(os.path.expanduser("~"), ".aws", nombre)


def guardar_perfil(perfil, c, region="us-east-1"):
    """Escribe el perfil en ~/.aws/credentials y ~/.aws/config (respeta AWS_SHARED_CREDENTIALS_FILE y AWS_CONFIG_FILE).
    La primera vez deja una copia .bak de cada archivo. Devuelve las rutas escritas."""
    if not re.fullmatch(r"[\w.\-@]+", perfil or ""):
        raise ValueError("Nombre de perfil no válido: usa letras, números, punto, guion o guion bajo.")
    rutas = []
    for var, nombre, seccion, valores in (
            ("AWS_SHARED_CREDENTIALS_FILE", "credentials", perfil,
             {"aws_access_key_id": c["access_key"], "aws_secret_access_key": c["secret_key"], "aws_session_token": c.get("session_token")}),
            ("AWS_CONFIG_FILE", "config", perfil if perfil == "default" else f"profile {perfil}",
             {"region": c.get("region") or region, "output": "json"})):
        ruta = _archivo(var, nombre)
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        if os.path.exists(ruta) and not os.path.exists(ruta + ".bak"):
            shutil.copy2(ruta, ruta + ".bak")
        cp = configparser.RawConfigParser()
        cp.read(ruta, encoding="utf-8")
        if cp.has_section(seccion):
            cp.remove_section(seccion)            # claves viejas (p. ej. un token anterior) no deben sobrevivir
        cp.add_section(seccion)
        for k, v in valores.items():
            if v:
                cp.set(seccion, k, v)
        with open(ruta, "w", encoding="utf-8") as f:
            cp.write(f)
        if os.name != "nt":
            os.chmod(ruta, 0o600)
        rutas.append(ruta)
    return rutas
