"""registro.py — cada traída, respaldo, envío y rollback queda en su carpeta con ID y fecha:

    <carpeta_registros>/<tipo>/<ID>/<AAAA-MM-DD_HH-MM-SS>_<acción>/
        definicion.json   {Name, ThemeArn, Definition[, DashboardPublishOptions]}: lo que había en QuickSight o lo enviado
        meta.json         acción, fecha, cuenta, región, huella, hojas, visuales, versión, resultado, relación con otros registros
        resumen.md        mapa del panel para trabajar con un LLM sin leer el JSON entero
        validacion.txt    (envíos) informe del validador
    <carpeta_registros>/<tipo>/<ID>/linea_base.json   copia de la última definición vigente en QuickSight

Acciones: traer · respaldo (justo antes de enviar o revertir) · envio · rollback.
"""
import datetime
import hashlib
import json
import os

import resumen as resumidor

ACCIONES = ("traer", "respaldo", "envio", "rollback")


def huella(definicion):
    """SHA-256 corto de la Definition con claves ordenadas: igual contenido = igual huella."""
    t = json.dumps(definicion, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(t.encode("utf-8")).hexdigest()[:16]


def escribir_json(ruta, obj):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, default=str)


def leer_json(ruta):
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


class Registro:
    def __init__(self, raiz, tipo, recurso_id):
        self.raiz = os.path.abspath(raiz)
        self.tipo, self.id = tipo, recurso_id
        self.carpeta = os.path.join(self.raiz, tipo, recurso_id)

    @property
    def linea_base(self):
        return os.path.join(self.carpeta, "linea_base.json")

    def nuevo(self, accion, contenido, extra=None):
        """Crea la carpeta del registro con definicion.json, meta.json y resumen.md. Devuelve (ruta, meta)."""
        assert accion in ACCIONES
        ahora = datetime.datetime.now()
        nombre = f"{ahora:%Y-%m-%d_%H-%M-%S}_{accion}"
        ruta = os.path.join(self.carpeta, nombre)
        n = 1
        while os.path.exists(ruta):                     # dos acciones en el mismo segundo
            n += 1
            ruta = os.path.join(self.carpeta, f"{nombre}_{n}")
        d = contenido.get("Definition", {})
        meta = {"registro": os.path.basename(ruta), "accion": accion, "fecha": ahora.isoformat(timespec="seconds"),
                "tipo": self.tipo, "recurso_id": self.id, "nombre": contenido.get("Name"), "tema": contenido.get("ThemeArn"),
                "huella": huella(d), "hojas": len(d.get("Sheets", [])),
                "visuales": sum(len(s.get("Visuals", [])) for s in d.get("Sheets", []))}
        meta.update(extra or {})
        escribir_json(os.path.join(ruta, "definicion.json"), contenido)
        escribir_json(os.path.join(ruta, "meta.json"), meta)
        with open(os.path.join(ruta, "resumen.md"), "w", encoding="utf-8") as f:
            f.write(resumidor.markdown(contenido, meta))
        return ruta, meta

    def actualizar_meta(self, ruta, **cambios):
        m = leer_json(os.path.join(ruta, "meta.json"))
        m.update(cambios)
        escribir_json(os.path.join(ruta, "meta.json"), m)
        return m

    def fijar_linea_base(self, contenido):
        escribir_json(self.linea_base, contenido)

    def base(self):
        try:
            return leer_json(self.linea_base)
        except FileNotFoundError:
            return None

    def historial(self):
        """Registros del recurso, del más reciente al más antiguo."""
        if not os.path.isdir(self.carpeta):
            return []
        out = []
        for n in sorted(os.listdir(self.carpeta), reverse=True):
            m = os.path.join(self.carpeta, n, "meta.json")
            if os.path.isfile(m):
                meta = leer_json(m)
                meta["ruta"] = os.path.join(self.carpeta, n)
                out.append(meta)
        return out

    def ultimo_envio(self):
        """Último envío exitoso que todavía no se revirtió."""
        for m in self.historial():
            if m["accion"] == "envio" and m.get("resultado") == "exitoso" and not m.get("revertido_por"):
                return m
        return None

    def ruta_segura(self, nombre):
        """Ruta de un registro de ESTE recurso a partir de su nombre (evita salir de la carpeta)."""
        r = os.path.abspath(os.path.join(self.carpeta, os.path.basename(nombre)))
        if not r.startswith(self.carpeta + os.sep) or not os.path.isfile(os.path.join(r, "meta.json")):
            raise FileNotFoundError(f"No existe el registro {nombre!r} para {self.tipo} {self.id}.")
        return r
