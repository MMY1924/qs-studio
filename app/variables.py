"""variables.py — la ÚNICA lista de variables del framework. El frontend dibuja su formulario desde aquí y la CLI pregunta
desde aquí: si se agrega una variable, aparece en los dos sin tocar nada más.

Se guardan en config.json (junto a qs.py). Nunca se guardan credenciales: el acceso sale del perfil de AWS o de
credenciales temporales que viven solo en memoria mientras corre el servidor.
"""
import json
import os
import re

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARCHIVO = os.environ.get("QS_STUDIO_CONFIG") or os.path.join(RAIZ, "config.json")

# Cada variable: nombre, etiqueta, ayuda, tipo (texto | lista | opciones | si_no | numero), defecto, obligatoria, patrón.
VARIABLES = [
    {"nombre": "perfil", "etiqueta": "Perfil de AWS", "tipo": "lista", "defecto": "", "obligatoria": False,
     "ayuda": "Perfil de ~/.aws/config con permisos de QuickSight. Vacío = credenciales del entorno o temporales."},
    {"nombre": "region", "etiqueta": "Región", "tipo": "texto", "defecto": "us-east-1", "obligatoria": True,
     "patron": r"[a-z]{2}(-gov)?-[a-z]+-\d", "ayuda": "Región donde vive QuickSight (p. ej. us-east-1)."},
    {"nombre": "cuenta", "etiqueta": "Cuenta de AWS", "tipo": "texto", "defecto": "", "obligatoria": False,
     "patron": r"\d{12}", "ayuda": "12 dígitos. Vacío = se detecta con «Probar conexión»."},
    {"nombre": "tipo", "etiqueta": "Tipo de panel", "tipo": "opciones", "defecto": "analisis", "obligatoria": True,
     "opciones": [["analisis", "Análisis"], ["tablero", "Tablero (dashboard)"]],
     "ayuda": "Análisis = donde se edita. Tablero = lo que ve el usuario final (cada envío crea una versión)."},
    {"nombre": "recurso_id", "etiqueta": "ID del análisis o tablero", "tipo": "texto", "defecto": "", "obligatoria": True,
     "patron": r"[\w\-]{1,512}", "ayuda": "Está en la URL de la consola: …/analyses/<ID> o …/dashboards/<ID>. «Buscar» los lista."},
    {"nombre": "ids_protegidos", "etiqueta": "IDs protegidos (solo lectura)", "tipo": "texto", "defecto": "", "obligatoria": False,
     "ayuda": "Separados por coma. Se pueden traer, pero el framework rechaza enviar o revertir contra ellos."},
    {"nombre": "publicar", "etiqueta": "Publicar la versión al enviar (tablero)", "tipo": "si_no", "defecto": True, "obligatoria": False,
     "ayuda": "Solo tableros: si es «no», la versión nueva queda creada pero el usuario sigue viendo la anterior."},
    {"nombre": "revertir_si_falla", "etiqueta": "Revertir solo si el envío falla", "tipo": "si_no", "defecto": True, "obligatoria": False,
     "ayuda": "Si QuickSight responde FAILED, se vuelve a enviar el respaldo tomado justo antes."},
    {"nombre": "carpeta_registros", "etiqueta": "Carpeta de registros", "tipo": "texto", "defecto": "registros", "obligatoria": True,
     "ayuda": "Cada traída, respaldo y envío queda en <carpeta>/<tipo>/<ID>/<fecha>_<acción>/. Relativa = junto a qs.py."},
    {"nombre": "espera_max_seg", "etiqueta": "Espera máxima (segundos)", "tipo": "numero", "defecto": 300, "obligatoria": True,
     "ayuda": "Cuánto esperar a que QuickSight termine de aplicar un cambio."},
]
POR_NOMBRE = {v["nombre"]: v for v in VARIABLES}


def defectos():
    return {v["nombre"]: v["defecto"] for v in VARIABLES}


def normalizar(valores):
    """Convierte y valida. Devuelve (variables, errores). Ignora claves que no están en VARIABLES."""
    out, errores = defectos(), []
    for k, v in (valores or {}).items():
        d = POR_NOMBRE.get(k)
        if not d:
            continue
        if d["tipo"] == "si_no":
            v = v if isinstance(v, bool) else str(v).strip().lower() in ("si", "sí", "s", "true", "1", "yes", "y")
        elif d["tipo"] == "numero":
            try:
                v = int(v)
            except (TypeError, ValueError):
                errores.append(f"{d['etiqueta']}: debe ser un número")
                continue
        else:
            v = "" if v is None else str(v).strip()
        out[k] = v
    for d in VARIABLES:
        v = out[d["nombre"]]
        if d["obligatoria"] and v in ("", None):
            errores.append(f"{d['etiqueta']}: obligatoria")
        elif d.get("patron") and v and not re.fullmatch(d["patron"], str(v)):
            errores.append(f"{d['etiqueta']}: valor no válido ({v!r})")
        elif d["tipo"] == "opciones" and v not in [o[0] for o in d["opciones"]]:
            errores.append(f"{d['etiqueta']}: elige una de {[o[0] for o in d['opciones']]}")
    return out, errores


def cargar():
    """Variables guardadas (o los valores por defecto). No valida: sirve para precargar el formulario."""
    try:
        with open(ARCHIVO, encoding="utf-8") as f:
            guardadas = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        guardadas = {}
    v = defectos()
    v.update({k: x for k, x in guardadas.items() if k in POR_NOMBRE})
    return v


def guardar(valores):
    v, _ = normalizar(valores)
    with open(ARCHIVO, "w", encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False, indent=2)
    return v


def carpeta_registros(v):
    c = v["carpeta_registros"] or "registros"
    return c if os.path.isabs(c) else os.path.join(RAIZ, c)


def protegidos(v):
    return {x.strip() for x in str(v.get("ids_protegidos", "")).split(",") if x.strip()}
