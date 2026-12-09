"""operaciones.py — lo que hace el framework, igual para la CLI y para el frontend:
  probar · buscar · traer · validar · enviar · rollback (deshacer el último envío) · restaurar (cualquier registro) · comparar

Garantías al escribir en QuickSight:
  - nada se envía sin pasar el validador (APTO) y nunca contra un ID protegido;
  - si QuickSight cambió desde la última traída (alguien editó en la consola) se detiene, salvo «forzar»;
  - justo antes de enviar se respalda lo que hay en QuickSight; el rollback vuelve exactamente a ese respaldo
    (en un tablero, vuelve a publicar la versión que estaba);
  - cada paso queda registrado en <registros>/<tipo>/<ID>/<fecha>_<acción>/.
"""
import json
import re
import threading
import time

import validar as validador
from aws import Conexion, Fallo
from registro import Registro, huella, leer_json
import variables as V

PAUSA = 3                                   # segundos entre consultas de estado (las pruebas lo ponen en 0)
CANDADO = threading.Lock()                   # una escritura a la vez
CLAVES_ID = {"FilterGroupId", "FilterId", "SourceFilterId", "SheetId", "TargetSheetId", "VisualId", "VisualIds",
             "ParameterControlId", "CustomActionId", "ElementId", "ComputationId"}


class Operaciones:
    def __init__(self, variables, credenciales=None, avisar=print, conexion=None):
        self.v, errores = V.normalizar(variables)
        if errores:
            raise Fallo("Revisa las variables:\n - " + "\n - ".join(errores))
        self.con = conexion or Conexion(self.v, credenciales)
        self.reg = Registro(V.carpeta_registros(self.v), self.v["tipo"], self.v["recurso_id"])
        self.avisar = avisar
        self.es_tablero = self.v["tipo"] == "tablero"

    # ------------------------------------------------------------------------------------------------ lectura
    def probar(self):
        ident = self.con.identidad()
        try:
            if self.es_tablero:
                d = self.con.api("describe_dashboard", DashboardId=self.v["recurso_id"])["Dashboard"]
                recurso = {"nombre": d.get("Name"), "estado": d.get("Version", {}).get("Status"),
                           "version_publicada": d.get("Version", {}).get("VersionNumber")}
            else:
                a = self.con.api("describe_analysis", AnalysisId=self.v["recurso_id"])["Analysis"]
                recurso = {"nombre": a.get("Name"), "estado": a.get("Status"), "actualizado": str(a.get("LastUpdatedTime"))}
        except Fallo as e:
            recurso = {"error": str(e)}
        return {**ident, "recurso": recurso, "protegido": self.v["recurso_id"] in V.protegidos(self.v)}

    def buscar(self):
        op, lista, clave = (("list_dashboards", "DashboardSummaryList", "DashboardId") if self.es_tablero
                            else ("list_analyses", "AnalysisSummaryList", "AnalysisId"))
        out, token = [], None
        while True:
            r = self.con.api(op, **({"NextToken": token} if token else {}))
            out += [{"id": x[clave], "nombre": x.get("Name"), "estado": x.get("Status"), "actualizado": str(x.get("LastUpdatedTime"))}
                    for x in r.get(lista, []) if x.get("Status") != "DELETED"]
            token = r.get("NextToken")
            if not token or len(out) > 2000:
                break
        return sorted(out, key=lambda x: x["actualizado"], reverse=True)

    def remoto(self):
        """Lo que hay hoy en QuickSight: (contenido para enviar, datos extra). En un tablero, la versión publicada."""
        rid = self.v["recurso_id"]
        if self.es_tablero:
            d = self.con.api("describe_dashboard", DashboardId=rid)["Dashboard"]
            n = d.get("Version", {}).get("VersionNumber")
            r = self.con.api("describe_dashboard_definition", DashboardId=rid, **({"VersionNumber": n} if n else {}))
            extra = {"version_publicada": n}
        else:
            r = self.con.api("describe_analysis_definition", AnalysisId=rid)
            extra = {"estado_quicksight": r.get("ResourceStatus")}
        contenido = {k: r[k] for k in validador.CAMPOS_ENVIO if r.get(k)}
        if not self.es_tablero:
            contenido.pop("DashboardPublishOptions", None)
        return contenido, extra

    def traer(self, accion="traer", extra=None):
        self.avisar(f"Trayendo {self.v['tipo']} {self.v['recurso_id']} …")
        contenido, info = self.remoto()
        ruta, meta = self.reg.nuevo(accion, contenido, {**info, "cuenta": self.con.cuenta, "region": self.v["region"], **(extra or {})})
        if accion in ("traer",):
            self.reg.fijar_linea_base(contenido)
        self.avisar(f"Registrado en {ruta}")
        return {**meta, "ruta": ruta}

    def validar(self, texto, hojas="", permitir_global=False, estricto=False):
        base = self.reg.base()
        propuesta, errores = validador.leer_texto(texto, (base or {}).get("Name", ""))
        if errores:
            return {"apto": False, "informe": "NO APTO PARA ENVIAR\n - " + "\n - ".join(errores), "propuesta": None}
        lineas, fallas, avisos = validador.validar(propuesta, base, hojas, permitir_global, self.v["tipo"], estricto)
        if base is None:
            lineas = ["(sin línea base de este ID: no se revisa el alcance; usa «Traer» primero)"] + lineas
        return {"apto": not fallas, "informe": validador.informe(lineas, fallas, avisos), "propuesta": propuesta,
                "fallas": len(fallas), "avisos": len(avisos)}

    def comparar(self, a, b=None):
        """Cambios entre dos registros (b vacío = línea base)."""
        ca = leer_json(self.reg.ruta_segura(a) + "/definicion.json")
        cb = leer_json(self.reg.ruta_segura(b) + "/definicion.json") if b else self.reg.base()
        if cb is None:
            raise Fallo("No hay línea base: usa «Traer» primero.")
        lineas, _ = validador.alcance(cb["Definition"], ca["Definition"], "", True)
        return lineas or ["sin diferencias"]

    # ----------------------------------------------------------------------------------------------- escritura
    def _exigir_escritura(self):
        if self.v["recurso_id"] in V.protegidos(self.v):
            raise Fallo(f"Rechazado: {self.v['recurso_id']} está en «IDs protegidos» (solo lectura).")

    def enviar(self, texto, hojas="", permitir_global=False, estricto=False, forzar=False, nota=""):
        self._exigir_escritura()
        with self._candado():
            val = self.validar(texto, hojas, permitir_global, estricto)
            if not val["apto"]:
                raise Fallo("No se envía: el validador dice NO APTO.\n\n" + val["informe"])
            propuesta = val["propuesta"]
            propuesta["Definition"] = corregir_ids(propuesta["Definition"], self.avisar)

            actual, info = self.remoto()
            base = self.reg.base()
            if base and huella(actual["Definition"]) != huella(base["Definition"]) and not forzar:
                raise Fallo("QuickSight cambió desde la última traída (¿alguien editó en la consola?). Nada se envió.\n"
                            "Trae de nuevo y rehaz el cambio sobre esa versión, o marca «forzar» si quieres pisarlo "
                            "(lo que hay ahora queda respaldado igual).")
            if huella(actual["Definition"]) == huella(propuesta["Definition"]) and actual.get("Name") == propuesta.get("Name") \
                    and actual.get("ThemeArn") == propuesta.get("ThemeArn"):
                raise Fallo("La propuesta es idéntica a lo que ya está en QuickSight: no hay nada que enviar.")

            r_resp, _ = self.reg.nuevo("respaldo", actual, {**info, "motivo": "antes de enviar"})
            self.avisar(f"Respaldo de lo vigente: {r_resp}")
            r_env, _ = self.reg.nuevo("envio", propuesta, {"respaldo": _n(r_resp), "resultado": "en_curso", "nota": nota,
                                                         "version_previa": info.get("version_publicada")})
            with open(r_env + "/validacion.txt", "w", encoding="utf-8") as f:
                f.write(val["informe"])

            ok, detalle = self._escribir(propuesta, f"Enviado con QS Studio {nota}".strip())
            if ok:
                meta = self.reg.actualizar_meta(r_env, resultado="exitoso", **detalle)
                self._refrescar_base()
                self.avisar("Envío exitoso." + (" Recarga (F5) la pestaña de QuickSight." if not self.es_tablero else ""))
                return {**meta, "ruta": r_env}
            meta = self.reg.actualizar_meta(r_env, resultado="fallido", **detalle)
            if self.v["revertir_si_falla"] and not self.es_tablero:
                self.avisar("El envío falló: se vuelve al respaldo …")
                ok2, _ = self._escribir(actual, "Reversión automática")
                self.reg.actualizar_meta(r_env, revertido_automatico=ok2)
            raise Fallo("QuickSight rechazó el cambio:\n" + "\n".join(detalle.get("errores", [])) +
                        ("\nEl tablero sigue publicando la versión anterior." if self.es_tablero else
                         "\nSe volvió al respaldo." if self.v["revertir_si_falla"] else "\nUsa «Rollback» para volver al respaldo."))

    def rollback(self, envio=None):
        """Deshace un envío (por defecto el último exitoso sin revertir) y deja la versión que estaba antes."""
        self._exigir_escritura()
        with self._candado():
            m = leer_json(self.reg.ruta_segura(envio) + "/meta.json") if envio else self.reg.ultimo_envio()
            if not m or m.get("accion") != "envio":
                raise Fallo("No hay envíos para deshacer en este ID.")
            if m.get("revertido_por"):
                raise Fallo(f"El envío {m['registro']} ya se revirtió ({m['revertido_por']}).")
            r_envio = self.reg.ruta_segura(m["registro"])
            previo = leer_json(self.reg.ruta_segura(m["respaldo"]) + "/definicion.json")
            actual, info = self.remoto()
            r_resp, _ = self.reg.nuevo("respaldo", actual, {**info, "motivo": f"antes de revertir {m['registro']}"})
            self.avisar(f"Respaldo de lo vigente: {r_resp}")
            if self.es_tablero and m.get("version_previa"):
                self.avisar(f"Volviendo a publicar la versión {m['version_previa']} del tablero …")
                self.con.api("update_dashboard_published_version", DashboardId=self.v["recurso_id"], VersionNumber=int(m["version_previa"]))
                ok, detalle = True, {"version_publicada": m["version_previa"]}
            else:
                ok, detalle = self._escribir(previo, f"Rollback de {m['registro']}")
            r_rb, meta = self.reg.nuevo("rollback", previo, {"revierte": m["registro"], "respaldo": _n(r_resp),
                                                            "resultado": "exitoso" if ok else "fallido", **detalle})
            if not ok:
                raise Fallo("QuickSight rechazó el rollback:\n" + "\n".join(detalle.get("errores", [])))
            self.reg.actualizar_meta(r_envio, revertido_por=meta["registro"])
            self._refrescar_base()
            self.avisar(f"Rollback hecho: {self.v['tipo']} vuelve a la versión de {m['respaldo']}.")
            return {**meta, "ruta": r_rb}

    def restaurar(self, registro):
        """Vuelve a enviar la definición de cualquier registro (pasa por el validador y respalda lo vigente)."""
        contenido = leer_json(self.reg.ruta_segura(registro) + "/definicion.json")
        return self.enviar(json.dumps(contenido, ensure_ascii=False), permitir_global=True, forzar=True,
                           nota=f"(restauración de {_n(registro)})")

    # ---------------------------------------------------------------------------------------------- internos
    def _candado(self):
        if not CANDADO.acquire(timeout=1):
            raise Fallo("Hay otra escritura en curso: espera a que termine.")
        return _Liberar()

    def _escribir(self, contenido, descripcion):
        """Update* + espera. Devuelve (ok, detalle)."""
        rid = self.v["recurso_id"]
        e = {"Name": contenido["Name"], "Definition": contenido["Definition"]}
        if contenido.get("ThemeArn"):
            e["ThemeArn"] = contenido["ThemeArn"]
        if self.es_tablero:
            if contenido.get("DashboardPublishOptions"):
                e["DashboardPublishOptions"] = contenido["DashboardPublishOptions"]
            self.avisar("Creando versión nueva del tablero …")
            r = self.con.api("update_dashboard", DashboardId=rid, VersionDescription=descripcion[:512], **e)
            ver = int(str(r.get("VersionArn", "")).rsplit("/", 1)[-1])
            st = self._esperar(lambda: self.con.api("describe_dashboard", DashboardId=rid, VersionNumber=ver)["Dashboard"]["Version"])
            detalle = {"version_nueva": ver, "estado": st.get("Status"), "errores": _errores(st)}
            if not str(st.get("Status")).endswith("SUCCESSFUL"):
                return False, detalle
            if self.v["publicar"]:
                self.con.api("update_dashboard_published_version", DashboardId=rid, VersionNumber=ver)
                self.avisar(f"Versión {ver} publicada.")
                detalle["publicada"] = True
            else:
                self.avisar(f"Versión {ver} creada sin publicar (variable «publicar» = no).")
            return True, detalle
        self.avisar("Enviando al análisis …")
        self.con.api("update_analysis", AnalysisId=rid, **e)
        st = self._esperar(lambda: self.con.api("describe_analysis", AnalysisId=rid)["Analysis"])
        return str(st.get("Status")).endswith("SUCCESSFUL"), {"estado": st.get("Status"), "errores": _errores(st)}

    def _esperar(self, consultar):
        limite = time.time() + self.v["espera_max_seg"]
        while True:
            st = consultar()
            if not str(st.get("Status", "")).endswith("IN_PROGRESS") or time.time() > limite:
                return st
            time.sleep(PAUSA)

    def _refrescar_base(self):
        contenido, _ = self.remoto()
        self.reg.fijar_linea_base(contenido)


class _Liberar:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        CANDADO.release()


def _n(ruta):
    return re.split(r"[\\/]", ruta.rstrip("/\\"))[-1]


def _errores(st):
    out = []
    for e in st.get("Errors") or []:
        out.append(f"{e.get('Type')}: {e.get('Message')}")
        out += [f"    en: {x.get('Path')}" for x in e.get("ViolatedEntities") or []]
    return out


def corregir_ids(definicion, avisar=print):
    """La API exige IDs [\\w-]+: los filtros del asistente de IA traen '#'. Se cambian por '-' en el ID y en sus referencias."""
    valido = re.compile(r"[\w\-]+", re.ASCII)
    mapa = {}

    def buscar(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in CLAVES_ID:
                    for s in (v if isinstance(v, list) else [v]):
                        if isinstance(s, str) and not valido.fullmatch(s):
                            mapa[s] = re.sub(r"[^\w\-]", "-", s, flags=re.ASCII)
                buscar(v)
        elif isinstance(x, list):
            for i in x:
                buscar(i)

    def cambiar(x):
        if isinstance(x, dict):
            return {k: cambiar(v) for k, v in x.items()}
        if isinstance(x, list):
            return [cambiar(i) for i in x]
        return mapa.get(x, x) if isinstance(x, str) else x

    buscar(definicion)
    if mapa:
        avisar(f"IDs ajustados al formato de la API: {len(mapa)}")
        return cambiar(definicion)
    return definicion
