"""Pruebas del flujo completo con la API de QuickSight simulada (botocore Stubber): traer, enviar, bloqueos, rollback de
análisis y de tablero, protección, reversión automática, credenciales y variables. Sin AWS: python tests/test_flujo.py"""
import json
import os
import sys
import tempfile
import unittest

import boto3
from botocore.stub import Stubber

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(AQUI), "app"))
import credenciales as C  # noqa: E402
import operaciones as O  # noqa: E402
import variables as V  # noqa: E402
from aws import Conexion, Fallo  # noqa: E402
from registro import leer_json  # noqa: E402

O.PAUSA = 0
CUENTA, RID = "123456789012", "panel-1"
ARN_DS = f"arn:aws:quicksight:us-east-1:{CUENTA}:dataset/ds"


def definicion(*hojas):
    return {"DataSetIdentifierDeclarations": [{"Identifier": "ds", "DataSetArn": ARN_DS}],
            "Sheets": [{"SheetId": f"s{i}", "Name": n} for i, n in enumerate(hojas or ("Inicio",))]}


class Base(unittest.TestCase):
    tipo = "analisis"

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.qs = boto3.client("quicksight", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")
        self.stub = Stubber(self.qs)
        self.stub.activate()
        self.v = {"region": "us-east-1", "cuenta": CUENTA, "tipo": self.tipo, "recurso_id": RID,
                  "carpeta_registros": self.dir, "espera_max_seg": 5}
        self.mensajes = []

    def tearDown(self):
        self.stub.deactivate()

    def ops(self, **extra):
        v = {**self.v, **extra}
        return O.Operaciones(v, avisar=self.mensajes.append, conexion=Conexion(V.normalizar(v)[0], cliente_qs=self.qs))

    # respuestas de la API simulada
    def r_def_analisis(self, d, nombre="Panel"):
        self.stub.add_response("describe_analysis_definition", {"AnalysisId": RID, "Name": nombre, "Definition": d,
                                                                "ResourceStatus": "UPDATE_SUCCESSFUL", "Status": 200})

    def r_update_analisis(self, estado="UPDATE_SUCCESSFUL", errores=None):
        self.stub.add_response("update_analysis", {"AnalysisId": RID, "UpdateStatus": "UPDATE_IN_PROGRESS", "Status": 202})
        self.stub.add_response("describe_analysis", {"Analysis": {"AnalysisId": RID, "Status": "UPDATE_IN_PROGRESS"}, "Status": 200})
        a = {"AnalysisId": RID, "Status": estado}
        if errores:
            a["Errors"] = [{"Type": "COLUMN_NOT_FOUND", "Message": errores}]
        self.stub.add_response("describe_analysis", {"Analysis": a, "Status": 200})

    def propuesta(self, d, nombre="Panel"):
        return json.dumps({"Name": nombre, "Definition": d})


class Analisis(Base):
    def test_traer_registra_y_fija_linea_base(self):
        self.r_def_analisis(definicion("A", "B"))
        m = self.ops().traer()
        self.assertEqual((m["accion"], m["hojas"]), ("traer", 2))
        for f in ("definicion.json", "meta.json", "resumen.md"):
            self.assertTrue(os.path.isfile(os.path.join(m["ruta"], f)))
        self.assertIn(os.path.join(self.dir, "analisis", RID), m["ruta"])
        self.assertEqual(self.ops().reg.base()["Definition"], definicion("A", "B"))

    def test_envio_y_rollback(self):
        v1, v2 = definicion("A"), definicion("A", "Nueva")
        self.r_def_analisis(v1)
        o = self.ops()
        o.traer()
        self.r_def_analisis(v1)                       # remoto antes de enviar
        self.r_update_analisis()
        self.r_def_analisis(v2)                       # nueva línea base
        m = o.enviar(self.propuesta(v2), nota="hoja nueva")
        self.assertEqual(m["resultado"], "exitoso")
        self.assertTrue(os.path.isfile(os.path.join(m["ruta"], "validacion.txt")))
        respaldo = leer_json(os.path.join(o.reg.carpeta, m["respaldo"], "definicion.json"))
        self.assertEqual(respaldo["Definition"], v1)
        self.assertEqual(o.reg.base()["Definition"], v2)

        self.r_def_analisis(v2)                       # remoto antes de revertir
        self.stub.add_response("update_analysis", {"AnalysisId": RID, "UpdateStatus": "UPDATE_IN_PROGRESS", "Status": 202},
                               {"AwsAccountId": CUENTA, "AnalysisId": RID, "Name": "Panel", "Definition": v1})   # envía v1 exacta
        self.stub.add_response("describe_analysis", {"Analysis": {"AnalysisId": RID, "Status": "UPDATE_SUCCESSFUL"}, "Status": 200})
        self.r_def_analisis(v1)
        rb = o.rollback()
        self.assertEqual((rb["accion"], rb["revierte"]), ("rollback", m["registro"]))
        self.assertEqual(o.reg.base()["Definition"], v1)
        self.assertIsNone(o.reg.ultimo_envio())       # ya no queda nada por deshacer
        with self.assertRaises(Fallo):
            o.rollback(m["registro"])
        self.stub.assert_no_pending_responses()

    def test_no_apto_no_llama_a_aws(self):
        mala = definicion("A")
        mala["Sheets"][0]["SheetId"] = "id con espacios"
        with self.assertRaises(Fallo) as e:
            self.ops().enviar(self.propuesta(mala))
        self.assertIn("NO APTO", str(e.exception))
        self.stub.assert_no_pending_responses()

    def test_cambio_en_consola_detiene_el_envio(self):
        self.r_def_analisis(definicion("A"))
        o = self.ops()
        o.traer()
        self.r_def_analisis(definicion("A", "editada en consola"))
        with self.assertRaises(Fallo) as e:
            o.enviar(self.propuesta(definicion("A", "mía")))
        self.assertIn("cambió desde la última traída", str(e.exception))
        self.assertEqual([m["accion"] for m in o.reg.historial()], ["traer"])     # nada se registró ni se envió

    def test_fallo_revierte_solo(self):
        v1 = definicion("A")
        self.r_def_analisis(v1)
        o = self.ops()
        o.traer()
        self.r_def_analisis(v1)
        self.r_update_analisis("UPDATE_FAILED", "columna x")
        self.stub.add_response("update_analysis", {"AnalysisId": RID, "UpdateStatus": "UPDATE_IN_PROGRESS", "Status": 202},
                               {"AwsAccountId": CUENTA, "AnalysisId": RID, "Name": "Panel", "Definition": v1})
        self.stub.add_response("describe_analysis", {"Analysis": {"AnalysisId": RID, "Status": "UPDATE_SUCCESSFUL"}, "Status": 200})
        with self.assertRaises(Fallo) as e:
            o.enviar(self.propuesta(definicion("A", "B")))
        self.assertIn("COLUMN_NOT_FOUND", str(e.exception))
        envio = next(m for m in o.reg.historial() if m["accion"] == "envio")
        self.assertEqual((envio["resultado"], envio["revertido_automatico"]), ("fallido", True))
        self.stub.assert_no_pending_responses()

    def test_protegido(self):
        with self.assertRaises(Fallo):
            self.ops(ids_protegidos=f"otro, {RID}").enviar(self.propuesta(definicion()))
        with self.assertRaises(Fallo):
            self.ops(ids_protegidos=RID).rollback()

    def test_identica_no_se_envia(self):
        self.r_def_analisis(definicion("A"))
        o = self.ops()
        o.traer()
        self.r_def_analisis(definicion("A"))
        with self.assertRaises(Fallo) as e:
            o.enviar(self.propuesta(definicion("A")))
        self.assertIn("idéntica", str(e.exception))


class Tablero(Base):
    tipo = "tablero"

    def r_publicado(self, version, d):
        self.stub.add_response("describe_dashboard", {"Dashboard": {"DashboardId": RID, "Name": "Panel",
                                                                    "Version": {"VersionNumber": version, "Status": "CREATION_SUCCESSFUL"}}, "Status": 200})
        self.stub.add_response("describe_dashboard_definition", {"DashboardId": RID, "Name": "Panel", "Definition": d, "Status": 200},
                               {"AwsAccountId": CUENTA, "DashboardId": RID, "VersionNumber": version})

    def test_envio_publica_y_rollback_vuelve_a_la_version_previa(self):
        v3, v4 = definicion("A"), definicion("A", "B")
        self.r_publicado(3, v3)
        o = self.ops()
        o.traer()
        self.r_publicado(3, v3)
        self.stub.add_response("update_dashboard", {"Arn": "a", "VersionArn": f"arn:x:dashboard/{RID}/version/4", "DashboardId": RID,
                                                    "CreationStatus": "CREATION_IN_PROGRESS", "Status": 202})
        self.stub.add_response("describe_dashboard", {"Dashboard": {"DashboardId": RID, "Version": {"VersionNumber": 4, "Status": "CREATION_SUCCESSFUL"}}, "Status": 200},
                               {"AwsAccountId": CUENTA, "DashboardId": RID, "VersionNumber": 4})
        self.stub.add_response("update_dashboard_published_version", {"DashboardId": RID, "Status": 200},
                               {"AwsAccountId": CUENTA, "DashboardId": RID, "VersionNumber": 4})
        self.r_publicado(4, v4)
        m = o.enviar(self.propuesta(v4))
        self.assertEqual((m["version_previa"], m["version_nueva"], m["publicada"]), (3, 4, True))

        self.r_publicado(4, v4)
        self.stub.add_response("update_dashboard_published_version", {"DashboardId": RID, "Status": 200},
                               {"AwsAccountId": CUENTA, "DashboardId": RID, "VersionNumber": 3})
        self.r_publicado(3, v3)
        rb = o.rollback()
        self.assertEqual(rb["version_publicada"], 3)
        self.assertEqual(o.reg.base()["Definition"], v3)
        self.stub.assert_no_pending_responses()


class Credenciales(unittest.TestCase):
    AK, SK, ST = "ASIAEJEMPLO123", "secreto/abc+def", "token//largo=="

    def test_formatos(self):
        bloques = [
            f'export AWS_ACCESS_KEY_ID="{self.AK}"\nexport AWS_SECRET_ACCESS_KEY="{self.SK}"\nexport AWS_SESSION_TOKEN="{self.ST}"',
            f"set AWS_ACCESS_KEY_ID={self.AK}\r\nset AWS_SECRET_ACCESS_KEY={self.SK}\r\nset AWS_SESSION_TOKEN={self.ST}",
            f'$Env:AWS_ACCESS_KEY_ID="{self.AK}"\n$Env:AWS_SECRET_ACCESS_KEY="{self.SK}"\n$Env:AWS_SESSION_TOKEN="{self.ST}"',
            f"[123_Rol]\naws_access_key_id={self.AK}\naws_secret_access_key={self.SK}\naws_session_token={self.ST}",
            json.dumps({"AccessKeyId": self.AK, "SecretAccessKey": self.SK, "SessionToken": self.ST}),
            f"{self.AK}\n{self.SK}\n{self.ST}",
        ]
        for b in bloques:
            c = C.leer(b)
            self.assertEqual((c["access_key"], c["secret_key"], c["session_token"]), (self.AK, self.SK, self.ST), b[:30])
            self.assertEqual(C.faltan(c), [])

    def test_una_por_una_y_faltantes(self):
        c = C.leer(self.AK)
        self.assertEqual(C.faltan(c), ["secret_key", "session_token"])
        c = C.leer(f"AWS_SECRET_ACCESS_KEY={self.SK}", c)
        self.assertEqual(C.faltan(c), ["session_token"])          # ASIA… exige token
        self.assertEqual(C.faltan({"access_key": "AKIAFIJA", "secret_key": "s"}), [])

    def test_guardar_perfil_sin_aws_cli(self):
        d = tempfile.mkdtemp()
        os.environ["AWS_SHARED_CREDENTIALS_FILE"] = os.path.join(d, "credentials")
        os.environ["AWS_CONFIG_FILE"] = os.path.join(d, "config")
        try:
            C.guardar_perfil("mi-perfil", {"access_key": self.AK, "secret_key": self.SK, "session_token": self.ST}, "us-east-1")
            C.guardar_perfil("mi-perfil", {"access_key": "AKIANUEVA", "secret_key": self.SK}, "us-east-2")   # reemplaza, sin token viejo
            s = boto3.Session(profile_name="mi-perfil")
            cred = s.get_credentials()
            self.assertEqual((cred.access_key, cred.token, s.region_name), ("AKIANUEVA", None, "us-east-2"))
        finally:
            del os.environ["AWS_SHARED_CREDENTIALS_FILE"], os.environ["AWS_CONFIG_FILE"]
        with self.assertRaises(ValueError):
            C.guardar_perfil("perfil con espacio", {}, "us-east-1")


class Variables(unittest.TestCase):
    def test_normalizar(self):
        v, err = V.normalizar({"tipo": "tablero", "recurso_id": "abc-123", "publicar": "no", "espera_max_seg": "60"})
        self.assertEqual(err, [])
        self.assertEqual((v["publicar"], v["espera_max_seg"], v["region"]), (False, 60, "us-east-1"))
        _, err = V.normalizar({"tipo": "otro", "recurso_id": "", "cuenta": "12"})
        self.assertEqual(len(err), 3)

    def test_frontend_y_backend_usan_las_mismas_variables(self):
        with open(os.path.join(os.path.dirname(AQUI), "web", "app.js"), encoding="utf-8") as f:
            js = f.read()
        self.assertIn("ESTADO.esquema", js)          # el formulario se dibuja desde /api/variables, no a mano
        for d in V.VARIABLES:
            self.assertTrue({"nombre", "etiqueta", "tipo", "defecto", "obligatoria", "ayuda"} <= set(d), d["nombre"])


class SinTerminal(unittest.TestCase):
    """Uso desde scripts: --si salta la confirmación; sin terminal y sin --si, falla en vez de quedarse esperando."""

    def setUp(self):
        sys.path.insert(0, os.path.dirname(AQUI))
        import qs
        self.qs = qs

    def test_si_no_pregunta(self):
        self.qs.confirmar("¿Enviar?", si=True)

    def test_sin_terminal_falla(self):
        original, self.qs.INTERACTIVO = self.qs.INTERACTIVO, False
        try:
            with self.assertRaises(Fallo):
                self.qs.confirmar("¿Enviar?")
        finally:
            self.qs.INTERACTIVO = original


if __name__ == "__main__":
    unittest.main(verbosity=1)
