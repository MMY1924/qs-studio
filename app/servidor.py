"""servidor.py — servidor local del frontend (solo 127.0.0.1). Sin dependencias: http.server de la biblioteca estándar.

Cada petición de la API lleva la cabecera X-Token (se genera al arrancar y va dentro de la página), así ninguna otra web
abierta en el navegador puede llamar a esta API. Las credenciales temporales pegadas en el frontend viven solo en la
memoria de este proceso.
"""
import json
import mimetypes
import os
import secrets
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import aws
import credenciales as C
import variables as V
from operaciones import Operaciones

WEB = os.path.join(V.RAIZ, "web")
TOKEN = secrets.token_urlsafe(24)
ESTADO = {"credenciales": None, "identidad": None}


def _ops(cuerpo, mensajes):
    valores = cuerpo.get("variables") or V.cargar()
    V.guardar(valores)                                   # lo que se ve en pantalla es lo que se usa y se recuerda
    return Operaciones(valores, ESTADO["credenciales"], avisar=mensajes.append)


def api_variables(_c, _m):
    return {"esquema": V.VARIABLES, "valores": V.cargar(), "perfiles": aws.perfiles(),
            "credenciales_en_memoria": ESTADO["identidad"]}


def api_guardar(c, _m):
    _, errores = V.normalizar(c.get("variables"))
    return {"valores": V.guardar(c.get("variables")), "errores": errores}


def api_credenciales(c, _m):
    """Pegar credenciales: se leen, se verifican con STS y quedan en memoria o se guardan como perfil."""
    if c.get("olvidar"):
        ESTADO.update(credenciales=None, identidad=None)
        return {"ok": True}
    cred = C.leer(c.get("texto", ""))
    falta = C.faltan(cred)
    if falta:
        raise aws.Fallo("Faltan datos en lo pegado: " + ", ".join(falta) + ". Pega el bloque completo del portal.")
    valores = {**V.cargar(), **{k: v for k, v in (c.get("variables") or {}).items() if k in V.POR_NOMBRE}}
    try:
        ident = C.verificar(cred, valores.get("region") or "us-east-1")
    except ValueError as e:
        raise aws.Fallo(str(e))
    if valores.get("cuenta") and valores["cuenta"] != ident["cuenta"]:
        raise aws.Fallo(f"Estas credenciales son de la cuenta {ident['cuenta']}, no de la cuenta {valores['cuenta']} escrita arriba. "
                        "Pega las de esa cuenta, o cambia la cuenta arriba (o déjala vacía) y repite.")
    perfil = (c.get("perfil") or "").strip()
    if perfil:
        rutas = C.guardar_perfil(perfil, cred, valores.get("region") or "us-east-1")
        valores.update(perfil=perfil, cuenta=valores.get("cuenta") or ident["cuenta"])
        V.guardar(valores)
        ESTADO.update(credenciales=None, identidad=None)
        return {**ident, "guardado_en": rutas, "perfil": perfil}
    ESTADO.update(credenciales=cred, identidad=ident)
    if not valores.get("cuenta"):
        valores["cuenta"] = ident["cuenta"]
        V.guardar(valores)
    return {**ident, "en_memoria": True}


def api_probar(c, m):
    return _ops(c, m).probar()


def api_buscar(c, m):
    return {"lista": _ops(c, m).buscar()}


def api_traer(c, m):
    return _ops(c, m).traer()


def api_historial(c, m):
    o = _ops(c, m)
    return {"historial": o.reg.historial(), "carpeta": o.reg.carpeta, "hay_base": o.reg.base() is not None,
            "ultimo_envio": (o.reg.ultimo_envio() or {}).get("registro")}


def api_validar(c, m):
    r = _ops(c, m).validar(c.get("texto", ""), c.get("hojas", ""), bool(c.get("global")), bool(c.get("estricto")))
    r.pop("propuesta", None)
    return r


def api_enviar(c, m):
    if not c.get("confirmado"):
        raise aws.Fallo("Falta la confirmación.")
    return _ops(c, m).enviar(c.get("texto", ""), c.get("hojas", ""), bool(c.get("global")), bool(c.get("estricto")),
                             bool(c.get("forzar")), c.get("nota", ""))


def api_rollback(c, m):
    if not c.get("confirmado"):
        raise aws.Fallo("Falta la confirmación.")
    return _ops(c, m).rollback(c.get("registro") or None)


def api_restaurar(c, m):
    if not c.get("confirmado"):
        raise aws.Fallo("Falta la confirmación.")
    return _ops(c, m).restaurar(c["registro"])


def api_comparar(c, m):
    return {"lineas": _ops(c, m).comparar(c["a"], c.get("b") or None)}


def api_archivo(c, m):
    """Contenido de un archivo de un registro (definicion.json, resumen.md, meta.json, validacion.txt)."""
    nombre = os.path.basename(c.get("archivo", ""))
    if nombre not in ("definicion.json", "resumen.md", "meta.json", "validacion.txt"):
        raise aws.Fallo("Archivo no permitido.")
    ruta = os.path.join(_ops(c, m).reg.ruta_segura(c["registro"]), nombre)
    if not os.path.exists(ruta):
        raise aws.Fallo(f"El registro no tiene {nombre}.")
    with open(ruta, encoding="utf-8") as f:
        return {"texto": f.read(), "ruta": ruta}


RUTAS = {"/api/variables": api_variables, "/api/guardar": api_guardar, "/api/credenciales": api_credenciales,
         "/api/probar": api_probar, "/api/buscar": api_buscar, "/api/traer": api_traer, "/api/historial": api_historial,
         "/api/validar": api_validar, "/api/enviar": api_enviar, "/api/rollback": api_rollback,
         "/api/restaurar": api_restaurar, "/api/comparar": api_comparar, "/api/archivo": api_archivo}


class Manejador(BaseHTTPRequestHandler):
    def log_message(self, *a):                    # silencio: los mensajes útiles van al frontend
        pass

    def _responder(self, codigo, cuerpo, tipo="application/json; charset=utf-8"):
        datos = cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(datos)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self):
        ruta = urlparse(self.path).path
        nombre = "index.html" if ruta in ("/", "/index.html") else os.path.basename(ruta)
        archivo = os.path.join(WEB, nombre)
        if not os.path.isfile(archivo):
            return self._responder(404, {"error": "no existe"})
        with open(archivo, "rb") as f:
            datos = f.read()
        if nombre == "index.html":
            datos = datos.replace(b"__TOKEN__", TOKEN.encode())
        self._responder(200, datos, (mimetypes.guess_type(nombre)[0] or "text/plain") + "; charset=utf-8")

    def do_POST(self):
        ruta = urlparse(self.path).path
        if self.headers.get("X-Token") != TOKEN:
            return self._responder(403, {"error": "Token inválido: recarga la página que abrió qs.py."})
        f = RUTAS.get(ruta)
        if not f:
            return self._responder(404, {"error": "ruta desconocida"})
        try:
            largo = int(self.headers.get("Content-Length") or 0)
            cuerpo = json.loads(self.rfile.read(largo) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self._responder(400, {"error": "Petición mal formada."})
        mensajes = []
        try:
            r = f(cuerpo, mensajes)
            self._responder(200, {"ok": True, "resultado": r, "mensajes": mensajes})
        except aws.Fallo as e:
            self._responder(200, {"ok": False, "error": str(e), "mensajes": mensajes})
        except FileNotFoundError as e:
            self._responder(200, {"ok": False, "error": str(e), "mensajes": mensajes})
        except Exception as e:  # noqa: BLE001 — cualquier otro error se muestra, no tumba el servidor
            traceback.print_exc()
            self._responder(200, {"ok": False, "error": f"Error inesperado: {e}", "mensajes": mensajes})


def servir(puerto=8765, abrir=True):
    for p in range(puerto, puerto + 20):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", p), Manejador)
            break
        except OSError:
            continue
    else:
        raise SystemExit(f"No hay puertos libres entre {puerto} y {puerto + 19}.")
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"QS Studio en {url}  (Ctrl+C para salir)")
    if abrir:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nQS Studio cerrado.")
    finally:
        srv.server_close()


if __name__ == "__main__":
    servir()
