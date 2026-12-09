"""Pruebas del validador (portadas de framework_qs y ampliadas). Sin AWS, sin pytest: python tests/test_validador.py
Cada regla tiene un caso bueno y uno malo."""
import copy
import json
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(AQUI), "app"))
import validar as V  # noqa: E402

try:
    import botocore  # noqa: F401
    HAY_BOTOCORE = True
except ImportError:
    HAY_BOTOCORE = False

DS = "ds"
COL = lambda n: {"DataSetIdentifier": DS, "ColumnName": n}


def visual(vid="v1", columna="valor", acciones=None, formato=None):
    cuerpo = {"VisualId": vid, "ChartConfiguration": {"FieldWells": {"Values": [
        {"NumericalMeasureField": {"FieldId": "f1", "Column": COL(columna)}}]}}}
    if acciones:
        cuerpo["Actions"] = acciones
    if formato:
        cuerpo["ConditionalFormatting"] = formato
    return {"KPIVisual": cuerpo}


def elem(eid, x, y, w, h, **extra):
    return {"ElementId": eid, "ElementType": "VISUAL", "XAxisLocation": f"{x}px", "YAxisLocation": f"{y}px",
            "Width": f"{w}px", "Height": f"{h}px", **extra}


def hoja(nombre="H1", visuales=None, elementos=None, controles=None, barra=None):
    sh = {"SheetId": "s-" + nombre, "Name": nombre, "Visuals": visuales or [visual()],
          "Layouts": [{"Configuration": {"FreeFormLayout": {"Elements": elementos or [elem("v1", 0, 0, 400, 300)]}}}]}
    if controles:
        sh["ParameterControls"] = controles
    if barra:
        sh["SheetControlLayouts"] = [{"Configuration": {"GridLayout": {"Elements": barra}}}]
    return sh


DECLARADOS = {"DataSetIdentifierDeclarations": [{"Identifier": DS, "DataSetArn": "arn:aws:quicksight:us-east-1:000000000000:dataset/ds"}],
              "ParameterDeclarations": [{"StringParameterDeclaration": {"Name": n, "ParameterValueType": "SINGLE_VALUED"}} for n in ("p", "q")]}


def defn(*hojas, **extra):
    return {**DECLARADOS, "Sheets": list(hojas) or [hoja()], **extra}


ESTRUCTURA = {"ID_DUPLICADO", "DATASET_NO_DECLARADO", "PARAMETRO_NO_DECLARADO", "ELEMENTO_HUERFANO"}


def claves(d, estructura=False, **kw):
    """Claves de las reglas que saltan. Por defecto solo las aprendidas; estructura=True solo las de estructura."""
    return sorted({k for k in (m.split(" | ")[0] for m in V.reglas(d, **kw)) if (k in ESTRUCTURA) == estructura})


def control(pid, param):
    return {"Dropdown": {"ParameterControlId": pid, "Title": "t", "SourceParameterName": param}}


def accion(ops):
    return [{"CustomActionId": "a1", "Name": "ir", "Trigger": "DATA_POINT_CLICK", "ActionOperations": ops}]


NAV = {"NavigationOperation": {"LocalNavigationConfiguration": {"TargetSheetId": "s-H2"}}}
SET = {"SetParametersOperation": {"ParameterValueConfigurations": [{"DestinationParameterName": "p", "Value": {
    "CustomValuesConfiguration": {"CustomValues": {"StringValues": ["x"]}}}}]}}


class Reglas(unittest.TestCase):
    def test_definicion_buena_no_dispara_nada(self):
        self.assertEqual(claves(defn()), [])

    def test_columna_uuid(self):
        self.assertEqual(claves(defn(hoja(visuales=[visual(columna="3f2b8c1e-0a4d-4c55-9b1e-1a2b3c4d5e6f")]))), ["COLUMN_NOT_FOUND"])
        self.assertEqual(claves(defn(hoja(visuales=[visual(columna="new_custo-123")]))), ["COLUMN_NOT_FOUND"])
        self.assertEqual(claves(defn(hoja(visuales=[visual(columna="Valor del indicador")]))), [])

    def test_alto_minimo(self):
        self.assertEqual(claves(defn(hoja(elementos=[elem("e1-aaaaaaaa", 0, 0, 400, 8)]))), ["ALTO_MINIMO"])
        self.assertEqual(claves(defn(hoja(elementos=[elem("e1-aaaaaaaa", 0, 0, 400, 12)]))), [])

    def test_filtro_lista(self):
        malo = defn(FilterGroups=[{"Filters": [{"CategoryFilter": {"Configuration": {"FilterListConfiguration": {
            "MatchOperator": "EQUALS", "CategoryValues": ["a"]}}}}]}])
        bueno = copy.deepcopy(malo)
        bueno["FilterGroups"][0]["Filters"][0]["CategoryFilter"]["Configuration"]["FilterListConfiguration"]["MatchOperator"] = "CONTAINS"
        self.assertEqual(claves(malo), ["FILTRO_LISTA_OPERADOR"])
        self.assertEqual(claves(bueno), [])

    def test_formato_condicional(self):
        fmt = lambda ex: [{"Cell": {"FieldId": "f1", "TextFormat": {"TextColor": {"Solid": {"Expression": ex, "Color": "#FFFFFF"}}}}}]
        mk = lambda ex: defn(hoja(visuales=[visual(formato=fmt(ex))]))
        self.assertEqual(claves(mk("{valor} > 1 AND {valor} < 5")), ["FORMATO_COND_AND"])
        self.assertEqual(claves(mk("sum({a}) * sum({b}) > 1")), ["FORMATO_COND_PRODUCTO"])
        self.assertEqual(claves(mk("sum({a}) / sum({b}) > 1")), [])
        self.assertEqual(claves(mk('{texto} = "rock and roll"')), [])          # 'and' dentro de un texto no cuenta

    def test_orden_de_acciones(self):
        self.assertEqual(claves(defn(hoja(visuales=[visual(acciones=accion([SET, NAV]))]))), ["ACCION_ORDEN"])
        self.assertEqual(claves(defn(hoja(visuales=[visual(acciones=accion([NAV, SET]))]))), [])

    def test_sourcecolumn_de_la_accion(self):
        op = lambda col: {"SetParametersOperation": {"ParameterValueConfigurations": [{"DestinationParameterName": "p", "Value": {
            "SourceColumn": COL(col)}}]}}
        self.assertEqual(claves(defn(hoja(visuales=[visual(acciones=accion([NAV, op("otra")]))]))), ["ACCION_SOURCECOLUMN"])
        self.assertEqual(claves(defn(hoja(visuales=[visual(acciones=accion([NAV, op("valor")]))]))), [])

    def test_destino_un_miembro_y_sourcefield(self):
        op = lambda val: {"SetParametersOperation": {"ParameterValueConfigurations": [{"DestinationParameterName": "p", "Value": val}]}}
        dos = {"SourceField": "f1", "SourceParameterName": "q"}
        self.assertEqual(claves(defn(hoja(visuales=[visual(acciones=accion([NAV, op(dos)]))]))), ["DESTINO_UN_MIEMBRO"])
        self.assertEqual(claves(defn(hoja(visuales=[visual(acciones=accion([NAV, op({"SourceField": "zzz"})]))]))), ["ACCION_SOURCEFIELD"])
        self.assertEqual(claves(defn(hoja(visuales=[visual(acciones=accion([NAV, op({"SourceField": "f1"})]))]))), [])

    def test_control_duplicado(self):
        self.assertEqual(claves(defn(hoja(controles=[control("c1", "pX"), control("c2", "pX")]))), ["CONTROL_DUPLICADO"])
        self.assertEqual(claves(defn(hoja(controles=[control("c1", "pX"), control("c2", "pY")]))), [])

    def test_barra_de_controles(self):
        ok = {"ElementId": "c1", "ElementType": "PARAMETER_CONTROL", "ColumnIndex": "0", "ColumnSpan": 6, "RowIndex": "0", "RowSpan": 1}
        self.assertEqual(claves(defn(hoja(barra=[ok]))), [])
        for cambio in ({"ColumnIndex": "12"}, {"ColumnSpan": 7}, {"RowSpan": 2}):
            self.assertEqual(claves(defn(hoja(barra=[{**ok, **cambio}]))), ["BARRA_CONTROLES"], cambio)

    def test_static_files(self):
        sf = [{"ImageStaticFile": {"StaticFileId": "abc", "Source": {"UrlOptions": {"Url": "https://x"}}}}]
        self.assertEqual(claves(defn(StaticFiles=sf), base=defn(), nuevo=False), ["STATIC_FILES"])      # agregado frente a la base
        self.assertEqual(claves(defn(StaticFiles=sf), base=defn(StaticFiles=sf), nuevo=False), [])      # ya estaba
        self.assertEqual(claves(defn(StaticFiles=sf), nuevo=True), ["STATIC_FILES"])                    # CreateAnalysis
        self.assertEqual(claves(defn(), nuevo=True), [])

    def test_solapes(self):
        a, b = elem("e1-aaaaaaaa", 0, 0, 400, 300), elem("e2-bbbbbbbb", 200, 100, 400, 300)
        self.assertEqual(claves(defn(hoja(elementos=[a, b]))), ["SOLAPE"])
        self.assertEqual(claves(defn(hoja(elementos=[a, elem("e2-bbbbbbbb", 400, 0, 400, 300)]))), [])        # pegados, no se pisan
        regla = {"Expression": '${p} = "x"', "ConfigurationOverrides": {"Visibility": "VISIBLE"}}
        self.assertEqual(claves(defn(hoja(elementos=[a, {**b, "RenderingRules": [regla]}]))), [])             # variante con regla
        self.assertEqual(claves(defn(hoja(elementos=[a, {**b, "Visibility": "HIDDEN"}]))), [])

    # ----------------------------------------------------------------- reglas de estructura (sirven para cualquier panel)
    def test_estructura_buena(self):
        self.assertEqual(claves(defn(), estructura=True), [])

    def test_id_duplicado(self):
        d = defn(hoja("A"), hoja("B"))                       # las dos hojas traen el visual v1
        self.assertEqual(claves(d, estructura=True), ["ID_DUPLICADO"])

    def test_dataset_no_declarado(self):
        d = defn(hoja(visuales=[visual()]))
        d["DataSetIdentifierDeclarations"] = []
        self.assertEqual(claves(d, estructura=True), ["DATASET_NO_DECLARADO"])

    def test_parametro_no_declarado(self):
        self.assertEqual(claves(defn(hoja(controles=[control("c1", "p")])), estructura=True), [])
        self.assertEqual(claves(defn(hoja(controles=[control("c1", "pX")])), estructura=True), ["PARAMETRO_NO_DECLARADO"])

    def test_elemento_huerfano(self):
        self.assertEqual(claves(defn(hoja(elementos=[elem("v1", 0, 0, 9, 99)])), estructura=True), [])
        self.assertEqual(claves(defn(hoja(elementos=[elem("no-existe", 0, 0, 9, 99)])), estructura=True), ["ELEMENTO_HUERFANO"])


class Entrada(unittest.TestCase):
    def test_formatos_aceptados(self):
        d = defn()
        for obj in ({"Name": "n", "Definition": d}, {"Name": "n", "Definition": d, "RequestId": "r", "Status": 200}, d):
            p, err = V.normalizar(obj, "n")
            self.assertEqual(err, [])
            self.assertEqual(sorted(p), ["Definition", "Name"])

    def test_json_mal_formado_dice_linea(self):
        p, err = V.leer_texto('{\n "Name": "x",\n "Definition": {,}\n}')
        self.assertIsNone(p)
        self.assertIn("línea 3", err[0])

    def test_sin_definition(self):
        self.assertTrue(V.normalizar({"Name": "x"})[1])
        self.assertTrue(V.normalizar([1, 2])[1])


@unittest.skipUnless(HAY_BOTOCORE, "falta botocore")
class EsquemaYAlcance(unittest.TestCase):
    def propuesta(self, d):
        return {"Name": "x", "Definition": d}

    def test_patron_de_id(self):
        f, asistente = V.esquema_y_patrones({"AwsAccountId": "1", "AnalysisId": "x", "Name": "x",
                                             "Definition": {"Sheets": [{"SheetId": "hoja con espacio", "Name": "x"}]}}, "UpdateAnalysis")
        self.assertTrue(any("SheetId" in x for x in f))

    def test_id_del_asistente_se_informa_aparte(self):
        f, asistente = V.esquema_y_patrones({"AwsAccountId": "1", "AnalysisId": "x", "Name": "x", "Definition": {
            "FilterGroups": [{"FilterGroupId": "MERLIN_FILTER#0#a"}]}}, "UpdateAnalysis")
        self.assertEqual(len(asistente), 1)
        self.assertFalse(any("MERLIN" in x for x in f))

    def test_color_en_minusculas(self):
        el = lambda c: {"Sheets": [{"SheetId": "s", "Name": "x", "Layouts": [{"Configuration": {"FreeFormLayout": {"Elements": [
            {"ElementId": "e", "ElementType": "VISUAL", "XAxisLocation": "0px", "YAxisLocation": "0px", "Width": "9px", "Height": "9px",
             "BackgroundStyle": {"Color": c}}]}}}]}]}
        malo, _ = V.esquema_y_patrones({"AwsAccountId": "1", "AnalysisId": "x", "Name": "x", "Definition": el("#1c5e99")}, "UpdateAnalysis")
        bueno, _ = V.esquema_y_patrones({"AwsAccountId": "1", "AnalysisId": "x", "Name": "x", "Definition": el("#1C5E99")}, "UpdateAnalysis")
        self.assertTrue(any("patrones" in x for x in malo))
        self.assertFalse(any("patrones" in x for x in bueno))

    def test_esquema_campo_inexistente(self):
        f, _ = V.esquema_y_patrones({"AwsAccountId": "1", "AnalysisId": "x", "Name": "x", "Definition": {"Sheets": [
            {"SheetId": "s", "Name": "x", "CampoQueNoExiste": 1}]}}, "UpdateAnalysis")
        self.assertTrue(any(x.startswith("esquema") for x in f))

    def test_alcance(self):
        base = defn(hoja("A"), hoja("B"))
        cambio_a = copy.deepcopy(base); cambio_a["Sheets"][0]["Name"] = "A"; cambio_a["Sheets"][0]["Visuals"] = []
        _, fallas = V.alcance(base, cambio_a, "A", False)
        self.assertEqual(fallas, [])
        _, fallas = V.alcance(base, cambio_a, "B", False)
        self.assertTrue(any("fuera de --hojas" in x for x in fallas))
        con_campo = {**base, "CalculatedFields": [{"Name": "c"}]}
        _, fallas = V.alcance(base, con_campo, "A", False)
        self.assertTrue(any("CalculatedFields" in x for x in fallas))
        _, fallas = V.alcance(base, con_campo, "A", True)                                               # --global
        self.assertEqual(fallas, [])
        param = {"StringParameterDeclaration": {"Name": "p", "ParameterValueType": "SINGLE_VALUED"}}
        _, fallas = V.alcance({**base, "ParameterDeclarations": [param]},
                              {**base, "ParameterDeclarations": [{"StringParameterDeclaration": {**param["StringParameterDeclaration"], "DefaultValues": {}}}]}, "A", False)
        self.assertTrue(any("parámetro existente" in x for x in fallas))

    def test_alcance_detallado(self):
        """IDs completos, títulos, visuales movidos de hoja y resumen con conteos."""
        largo = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
        base = defn(hoja("A", visuales=[visual("v1"), visual(largo)]), hoja("B"))
        base["Sheets"][1]["Visuals"] = [visual("v9")]
        nuevo = copy.deepcopy(base)
        movido = nuevo["Sheets"][0]["Visuals"].pop(1)
        movido["KPIVisual"]["Title"] = {"FormatText": {"RichText": "<visual-title><b>Mapa</b></visual-title>"}}
        nuevo["Sheets"][1]["Visuals"].append(movido)
        lineas, _ = V.alcance(base, nuevo, "", True)
        texto = "\n".join(lineas)
        self.assertIn(f"> visual {largo} (KPIVisual) «Mapa» movido desde 'A' y modificado", texto)
        self.assertNotIn("eliminado", texto)                       # el movido no se informa también como eliminado
        self.assertTrue(lineas[0].startswith("RESUMEN: ") and "1 visuales movidos" in lineas[0])

    def test_filtro_varias_hojas(self):
        def caso(control, con_default):
            f = {"FilterId": "f", "Column": COL("x"), "Configuration": {"FilterListConfiguration": {"MatchOperator": "CONTAINS"}}}
            if con_default:
                f["DefaultFilterControlConfiguration"] = {"Title": "X", "ControlOptions": {"DefaultDropdownOptions": {"Type": "MULTI_SELECT"}}}
            alcance = {"SelectedSheets": {"SheetVisualScopingConfigurations": [{"SheetId": "s-A", "Scope": "ALL_VISUALS"},
                                                                                 {"SheetId": "s-B", "Scope": "ALL_VISUALS"}]}}
            a, b = hoja("A"), hoja("B")
            a["FilterControls"] = [control]
            return claves(defn(a, b, FilterGroups=[{"FilterGroupId": "g", "Filters": [{"CategoryFilter": f}], "ScopeConfiguration": alcance,
                                                    "CrossDataset": "SINGLE_DATASET"}]))
        dropdown = {"Dropdown": {"FilterControlId": "c", "Title": "X", "SourceFilterId": "f"}}
        cruzado = {"CrossSheet": {"FilterControlId": "c", "SourceFilterId": "f"}}
        self.assertIn("FILTRO_VARIAS_HOJAS", caso(dropdown, False))     # lo que la API rechazó en la prueba real
        self.assertIn("FILTRO_VARIAS_HOJAS", caso(cruzado, False))      # CrossSheet sin default en el filtro
        self.assertNotIn("FILTRO_VARIAS_HOJAS", caso(cruzado, True))

    def test_tablero_usa_su_esquema(self):
        p = {"Name": "x", "Definition": defn(), "DashboardPublishOptions": {"ExportToCSVOption": {"AvailabilityStatus": "ENABLED"}}}
        _, fallas, _ = V.validar(p, None, tipo="tablero")
        self.assertEqual(fallas, [])
        _, fallas, _ = V.validar({**p, "DashboardPublishOptions": {"OpcionInventada": 1}}, None, tipo="tablero")
        self.assertTrue(any(x.startswith("esquema") for x in fallas))

    def test_problema_previo_es_aviso(self):
        malo = defn(hoja(elementos=[elem("v1", 0, 0, 400, 5)]))           # alto 5 px
        _, fallas, avisos = V.validar({"Name": "x", "Definition": malo}, {"Name": "x", "Definition": malo})
        self.assertEqual(fallas, [])
        self.assertEqual(len(avisos), 1)
        _, fallas, _ = V.validar({"Name": "x", "Definition": malo}, {"Name": "x", "Definition": defn()})
        self.assertTrue(any("ALTO_MINIMO" in x for x in fallas))


if __name__ == "__main__":
    unittest.main(verbosity=1)
