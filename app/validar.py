"""validar.py — revisa la estructura de una definición de análisis o tablero ANTES de enviarla a QuickSight, sin llamar a AWS:
  0. Forma del archivo: JSON legible y con Definition (acepta {Name, ThemeArn, Definition}, la respuesta completa de
     Describe*Definition o la Definition suelta).
  1. Esquema de UpdateAnalysis / UpdateDashboard / CreateAnalysis (modelo de botocore): campos, tipos, valores permitidos.
  2. Patrones de la API (IDs [\\w-]+, colores #RRGGBB en mayúsculas). Los IDs con '#' que crea el asistente de IA de la
     consola se informan aparte: se corrigen solos al enviar.
  3. Reglas de estructura (sirven para cualquier panel: IDs duplicados, datasets y parámetros no declarados, elementos
     de disposición huérfanos) y reglas aprendidas de errores reales de la API (cada una explica el error que evita).
  4. Alcance frente a la línea base: con hojas permitidas falla si cambia otra hoja, un filtro de otras hojas o algo
     global (campos calculados, parámetros existentes, opciones); «global» permite cambios globales a propósito.
Las reglas del punto 3 solo fallan por problemas NUEVOS respecto a la línea base (lo que ya estaba mal se lista como
aviso); en modo estricto fallan todos.
"""
import itertools
import json
import re

OPERACION = {"analisis": "UpdateAnalysis", "tablero": "UpdateDashboard", "nuevo": "CreateAnalysis"}

UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
AGREGADOS = r"(?:sum|avg|count|distinct_count|distinctCount|min|max|median|stdev|stdevp|var|varp|sumIf|avgIf|countIf)"
OPERADORES_LISTA_VALIDOS = {"CONTAINS", "DOES_NOT_CONTAIN"}
ALTO_MIN_PX = 12
COL_INDEX_MAX, COL_SPAN_MAX, ROW_SPAN = 11, 6, 1


def nodos(x, ruta=""):
    """Recorre todos los diccionarios del JSON devolviendo (ruta, dict)."""
    if isinstance(x, dict):
        yield ruta, x
        for k, v in x.items():
            yield from nodos(v, f"{ruta}.{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from nodos(v, f"{ruta}[{i}]")


def px(s):
    return int(float(str(s).replace("px", "")))


def tipo_y_cuerpo(w):
    t = next(iter(w))
    return t, w[t]


def elementos_freeform(sh):
    for lay in sh.get("Layouts", []):
        ff = (lay.get("Configuration") or {}).get("FreeFormLayout")
        if ff:
            return ff.get("Elements", [])
    return []


def sin_literales(expr):
    """Quita textos entre comillas y referencias {campo} para que 'and' o '*' dentro de ellos no cuenten."""
    expr = re.sub(r'"[^"]*"|\'[^\']*\'', '""', expr)
    return re.sub(r"\{[^}]*\}", "{}", expr)


def producto_de_agregados(s):
    """True si hay un agregado seguido de '*' y otro agregado: sum(a) * sum(b), con paréntesis anidados."""
    fin_previo = None
    for m in re.finditer(rf"\b{AGREGADOS}\s*\(", s):
        if m.start() < (fin_previo or 0):
            continue                      # agregado anidado dentro del anterior
        prof, i = 1, m.end()
        while i < len(s) and prof:
            prof += (s[i] == "(") - (s[i] == ")")
            i += 1
        if fin_previo is not None and re.fullmatch(r"\s*\*\s*", s[fin_previo:m.start()]):
            return True
        fin_previo = i
    return False


# ---------------------------------------------------------------------------------------------------------------
# REGLAS. Cada una devuelve mensajes "CLAVE | ubicación | explicación y solución".
# ---------------------------------------------------------------------------------------------------------------

def regla_columna_con_id_interno(d):
    """COLUMN_NOT_FOUND: ColumnName con forma de UUID o 'new_custo-' (ID interno del editor, no el nombre)."""
    vistos = set()
    for ruta, n in nodos(d):
        c = n.get("ColumnName")
        if isinstance(c, str) and "DataSetIdentifier" in n and (UUID.fullmatch(c) or c.startswith("new_custo-")) and c not in vistos:
            vistos.add(c)
            yield (f"COLUMN_NOT_FOUND | columna {c!r} | ColumnName parece un ID interno (UUID o new_custo-): la API responde "
                   f"COLUMN_NOT_FOUND. Usa el nombre visible de la columna del dataset o del campo calculado. Ejemplo en {ruta}")


def regla_alto_minimo(d):
    """Un elemento FreeForm de menos de 12 px de alto no se puede guardar."""
    for sh in d.get("Sheets", []):
        for e in elementos_freeform(sh):
            if px(e["Height"]) < ALTO_MIN_PX:
                yield (f"ALTO_MINIMO | hoja '{sh['Name']}' elemento {e['ElementId'][:8]} | alto {e['Height']} < {ALTO_MIN_PX}px. "
                       f"La API responde: «ElementHeight is {e['Height']}, which is smaller than minimum height: {ALTO_MIN_PX}px.» "
                       f"Sube el alto a {ALTO_MIN_PX}px o más")


def regla_lista_de_filtro(d):
    """FilterListConfiguration admite solo CONTAINS y DOES_NOT_CONTAIN."""
    for ruta, n in nodos(d):
        f = n.get("FilterListConfiguration")
        if isinstance(f, dict) and f.get("MatchOperator") not in OPERADORES_LISTA_VALIDOS:
            yield (f"FILTRO_LISTA_OPERADOR | {ruta} | MatchOperator {f.get('MatchOperator')!r} . La API responde: «Filter: <id> "
                   f"FilterListConfiguration Match Operator must be [CONTAINS, DOES_NOT_CONTAIN]». Usa CONTAINS o DOES_NOT_CONTAIN")


def regla_formato_condicional(d):
    """Expresiones de formato condicional: sin AND y sin productos de agregados."""
    for sh in d.get("Sheets", []):
        for w in sh.get("Visuals", []):
            t, v = tipo_y_cuerpo(w)
            for _, n in nodos(v.get("ConditionalFormatting") or {}):
                ex = n.get("Expression")
                if not isinstance(ex, str):
                    continue
                s = sin_literales(ex)
                lugar = f"hoja '{sh['Name']}' visual {v['VisualId'][:8]}"
                if re.search(r"\bAND\b", s, re.I):
                    yield (f"FORMATO_COND_AND | {lugar} | la expresión {ex!r} usa AND. La API responde: «INVALID_CONDITIONAL_FORMATTING_EXPRESSION: "
                           f"... Unsupported Conditions and Operators used in Conditional Formatting Expression». Solución: campo calculado "
                           f"por fila que ya traiga la condición (1/0) y la expresión MAX({{campo}}) > 0")
                if producto_de_agregados(s):
                    yield (f"FORMATO_COND_PRODUCTO | {lugar} | la expresión {ex!r} multiplica agregados. La API responde: «INVALID_CONDITIONAL_FORMATTING_EXPRESSION: "
                           f"... Unsupported aggregation function :* in conditional formatting expression». Solución: campo calculado por fila "
                           f"con el producto y la expresión MAX({{campo}}) > 0")


def regla_acciones(d):
    """SetParametersOperation después de NavigationOperation; SourceColumn dentro de los campos del visual."""
    for sh in d.get("Sheets", []):
        for w in sh.get("Visuals", []):
            t, v = tipo_y_cuerpo(w)
            campos = set()
            for _, n in nodos((v.get("ChartConfiguration") or {}).get("FieldWells", {})):
                c = n.get("Column")
                if isinstance(c, dict) and "FieldId" in n:
                    campos.add(c.get("ColumnName"))
            for acc in v.get("Actions", []) or []:
                ops = [next(iter(o)) for o in acc.get("ActionOperations", [])]
                if "NavigationOperation" in ops and "SetParametersOperation" in ops \
                        and ops.index("SetParametersOperation") < ops.index("NavigationOperation"):
                    yield (f"ACCION_ORDEN | hoja '{sh['Name']}' visual {v['VisualId'][:8]} acción '{acc.get('Name')}' | "
                           f"La API responde: «Custom Action: <id> SetParametersOperation must be used after NavigationOperation in operations list». "
                           f"Antepón NavigationOperation (a la misma hoja si no cambias de hoja)")
                for _, n in nodos(acc):
                    sc = n.get("SourceColumn")
                    if isinstance(sc, dict) and sc.get("ColumnName") not in campos:
                        yield (f"ACCION_SOURCECOLUMN | hoja '{sh['Name']}' visual {v['VisualId'][:8]} acción '{acc.get('Name')}' | "
                               f"SourceColumn {sc.get('ColumnName')!r} no está en el visual. La API responde: «Visual Custom Action: <id> at column "
                               f"{sc.get('ColumnName')} does not exist in visual hierarchy». Usa un campo del visual (p. ej. el eje)")


def regla_destino_parametro(d):
    """DestinationParameterValueConfiguration.Value: solo 1 miembro; SourceField debe ser un FieldId del visual."""
    for sh in d.get("Sheets", []):
        for w in sh.get("Visuals", []):
            t, v = tipo_y_cuerpo(w)
            fids = {n["FieldId"] for _, n in nodos((v.get("ChartConfiguration") or {}).get("FieldWells", {})) if "FieldId" in n}
            for acc in v.get("Actions", []) or []:
                for _, n in nodos(acc):
                    val = n.get("Value")
                    if "DestinationParameterName" in n and isinstance(val, dict):
                        lugar = f"hoja '{sh['Name']}' visual {v['VisualId'][:8]} acción '{acc.get('Name')}' parámetro {n['DestinationParameterName']}"
                        if len(val) != 1:
                            yield (f"DESTINO_UN_MIEMBRO | {lugar} | Value trae {sorted(val)}. La API responde: «Only 1 member of "
                                   f"[customValuesConfiguration, selectAllValueOptions, sourceParameterName, sourceField, sourceColumn] should be "
                                   f"provided for structure DestinationParameterValueConfiguration». Deja uno solo")
                        sf = val.get("SourceField")
                        if sf is not None and sf not in fids:
                            yield (f"ACCION_SOURCEFIELD | {lugar} | SourceField {sf!r} no es un FieldId del visual: usa el FieldId de un campo "
                                   f"de sus FieldWells (p. ej. el eje)")


def regla_control_duplicado(d):
    """Un parámetro no puede tener dos controles en la misma hoja."""
    for sh in d.get("Sheets", []):
        usados = {}
        for c in sh.get("ParameterControls", []):
            t, b = tipo_y_cuerpo(c)
            usados.setdefault(b.get("SourceParameterName"), []).append(b.get("ParameterControlId", "?")[:8])
        for p, ids in usados.items():
            if len(ids) > 1:
                yield (f"CONTROL_DUPLICADO | hoja '{sh['Name']}' parámetro {p} | tiene {len(ids)} controles ({', '.join(ids)}). La API responde: «Duplicate SourceParameterName: {p} referenced in Parameter "
                       f"control». Un parámetro por control en cada hoja; usa parámetros propios por grupo")


def regla_barra_de_controles(d):
    """Barra superior (SheetControlLayouts): ColumnIndex <= 11, ColumnSpan <= 6, RowSpan 1."""
    for sh in d.get("Sheets", []):
        for lay in sh.get("SheetControlLayouts", []) or []:
            for e in (lay.get("Configuration", {}).get("GridLayout", {}) or {}).get("Elements", []):
                ci, cs, rs = int(e.get("ColumnIndex", 0)), int(e.get("ColumnSpan", 1)), int(e.get("RowSpan", 1))
                if ci > COL_INDEX_MAX or cs > COL_SPAN_MAX or rs != ROW_SPAN:
                    yield (f"BARRA_CONTROLES | hoja '{sh['Name']}' elemento {e.get('ElementId', '?')[:8]} | ColumnIndex={ci}, "
                           f"ColumnSpan={cs}, RowSpan={rs}. La API responde: «Invalid element column index or column span, column index is no more "
                           f"than {COL_INDEX_MAX} and column span is no more than {COL_SPAN_MAX}.» o «Invalid element row index or row span, row span is "
                           f"no more than {ROW_SPAN}.»")


def regla_filtro_varias_hojas(d):
    """Filtro con alcance en varias hojas (o en todas): sus controles deben ser CrossSheet y el filtro debe traer
    DefaultFilterControlConfiguration."""
    varias = {}
    for g in d.get("FilterGroups", []):
        sc = g.get("ScopeConfiguration") or {}
        if "AllSheets" in sc or len((sc.get("SelectedSheets") or {}).get("SheetVisualScopingConfigurations", [])) > 1:
            for f in g.get("Filters", []):
                b = tipo_y_cuerpo(f)[1]
                varias[b.get("FilterId")] = "DefaultFilterControlConfiguration" in b
    for sh in d.get("Sheets", []):
        for c in sh.get("FilterControls", []):
            t, b = tipo_y_cuerpo(c)
            fid = b.get("SourceFilterId")
            if fid not in varias:
                continue
            if t != "CrossSheet" or not varias[fid]:
                yield (f"FILTRO_VARIAS_HOJAS | hoja '{sh['Name']}' control {b.get('FilterControlId')} | el filtro {fid} tiene alcance en "
                       f"varias hojas. La API responde: «Source Filter: {fid} is scoped to more than one sheet. Filter must contain "
                       f"DefaultFilterControlConfiguration and Filter Control must use the filter defined default». Pon el título y las "
                       f"opciones del control en el filtro (DefaultFilterControlConfiguration) y en cada hoja usa "
                       f"{{\"CrossSheet\": {{\"FilterControlId\", \"SourceFilterId\"}}}}")


def regla_solapes(d):
    """Dos elementos FreeForm visibles por defecto y sin reglas de visibilidad no deben pisarse."""
    for sh in d.get("Sheets", []):
        fijos = [(e["ElementId"], px(e["XAxisLocation"]), px(e["YAxisLocation"]), px(e["Width"]), px(e["Height"]))
                 for e in elementos_freeform(sh)
                 if e.get("Visibility", "VISIBLE") != "HIDDEN" and not e.get("RenderingRules")]
        for p, q in itertools.combinations(fijos, 2):
            if p[1] < q[1] + q[3] and q[1] < p[1] + p[3] and p[2] < q[2] + q[4] and q[2] < p[2] + p[4]:
                a, b = sorted((p[0][:8], q[0][:8]))
                yield (f"SOLAPE | hoja '{sh['Name']}' elementos {a} y {b} | se pisan en el lienzo. Mueve uno o ponle una "
                       f"RenderingRule si es una variante que solo se muestra a veces (los que tienen reglas no se revisan)")


def regla_ids_duplicados(d):
    """Hojas, visuales, controles, cuadros de texto, grupos de filtros y filtros con el mismo ID: la API los rechaza."""
    claves = {"SheetId": "hoja", "VisualId": "visual", "ParameterControlId": "control", "FilterControlId": "control",
              "SheetTextBoxId": "cuadro de texto", "SheetImageId": "imagen", "FilterGroupId": "grupo de filtros", "FilterId": "filtro"}
    vistos = {}
    for ruta, n in nodos(d):
        if ".Layouts" in ruta or ".Actions" in ruta or ".ScopeConfiguration" in ruta or ".DefaultFilterControlConfiguration" in ruta:
            continue                  # ahí los IDs son referencias, no declaraciones
        for k, tipo in claves.items():
            if isinstance(n.get(k), str):
                vistos.setdefault((tipo, n[k]), []).append(ruta)
    for (tipo, i), rutas in vistos.items():
        if len(rutas) > 1:
            yield (f"ID_DUPLICADO | {tipo} {i[:36]} | aparece {len(rutas)} veces ({rutas[0]} y {rutas[1]}). Cada {tipo} necesita un ID "
                   f"único: genera uno nuevo (uuid) en la copia")


def regla_dataset_no_declarado(d):
    """Todo DataSetIdentifier usado debe estar en DataSetIdentifierDeclarations."""
    declarados = {x.get("Identifier") for x in d.get("DataSetIdentifierDeclarations", [])}
    malos = {}
    for ruta, n in nodos(d):
        i = n.get("DataSetIdentifier")
        if isinstance(i, str) and i not in declarados and ".DataSetIdentifierDeclarations" not in ruta:
            malos.setdefault(i, ruta)
    for i, ruta in malos.items():
        yield (f"DATASET_NO_DECLARADO | dataset {i!r} | se usa en {ruta} pero no está en DataSetIdentifierDeclarations "
               f"(declarados: {', '.join(sorted(x for x in declarados if x)) or 'ninguno'}). Decláralo o usa un identificador existente")


def regla_parametro_no_declarado(d):
    """Controles y acciones solo pueden apuntar a parámetros declarados en ParameterDeclarations."""
    declarados = {tipo_y_cuerpo(p)[1].get("Name") for p in d.get("ParameterDeclarations", [])}
    malos = {}
    for ruta, n in nodos(d):
        for k in ("SourceParameterName", "DestinationParameterName"):
            p = n.get(k)
            if isinstance(p, str) and p not in declarados:
                malos.setdefault(p, ruta)
    for p, ruta in malos.items():
        yield (f"PARAMETRO_NO_DECLARADO | parámetro {p!r} | se usa en {ruta} pero no está en ParameterDeclarations. "
               f"Decláralo o corrige el nombre (distingue mayúsculas)")


def regla_elemento_huerfano(d):
    """Cada elemento de la disposición debe apuntar a un visual, control, texto o imagen que exista en su hoja."""
    for sh in d.get("Sheets", []):
        existentes = {tipo_y_cuerpo(v)[1].get("VisualId") for v in sh.get("Visuals", [])}
        existentes |= {tipo_y_cuerpo(c)[1].get("ParameterControlId") for c in sh.get("ParameterControls", [])}
        existentes |= {tipo_y_cuerpo(c)[1].get("FilterControlId") for c in sh.get("FilterControls", [])}
        existentes |= {t.get("SheetTextBoxId") for t in sh.get("TextBoxes", [])}
        existentes |= {i.get("SheetImageId") for i in sh.get("Images", [])}
        for lay in sh.get("Layouts", []):
            for conf in (lay.get("Configuration") or {}).values():
                elementos = list((conf or {}).get("Elements", []))
                for sec in (conf or {}).get("Sections", []) or []:          # SectionBasedLayout
                    for _, n in nodos(sec):
                        if "ElementId" in n and "ElementType" in n:
                            elementos.append(n)
                for e in elementos:
                    if e.get("ElementId") not in existentes:
                        yield (f"ELEMENTO_HUERFANO | hoja '{sh.get('Name')}' elemento {str(e.get('ElementId'))[:36]} ({e.get('ElementType')}) | "
                               f"la disposición lo coloca pero no existe en la hoja. Quita el elemento o agrega el objeto con ese ID")


REGLAS = [regla_ids_duplicados, regla_dataset_no_declarado, regla_parametro_no_declarado, regla_elemento_huerfano,
          regla_columna_con_id_interno, regla_alto_minimo, regla_lista_de_filtro, regla_formato_condicional,
          regla_acciones, regla_destino_parametro, regla_control_duplicado, regla_barra_de_controles, regla_filtro_varias_hojas,
          regla_solapes]


def reglas(d, base=None, nuevo=False):
    """Mensajes de todas las reglas sobre la definición d (más la de StaticFiles, que depende de la línea base)."""
    out = [m for r in REGLAS for m in r(d)]
    sf = {x.get(next(iter(x)), {}).get("StaticFileId") for x in d.get("StaticFiles", [])}
    sf_base = {x.get(next(iter(x)), {}).get("StaticFileId") for x in (base or {}).get("StaticFiles", [])}
    nuevos = sf if nuevo else sf - sf_base
    if nuevos:
        out.append(f"STATIC_FILES | {len(nuevos)} archivo(s) estático(s) | los StaticFiles no se pueden copiar entre análisis "
                   f"(la API responde «STATIC_FILE_SOURCE_FETCH_ERROR: Failed to download static file: <id>»). Quítalos, o carga la "
                   f"imagen en la consola y reutiliza su StaticFile con traer")
    return out


# ---------------------------------------------------------------------------------------------------------------
# Esquema, patrones y alcance
# ---------------------------------------------------------------------------------------------------------------

ID_ASISTENTE = re.compile(r"^MERLIN_[\w#\-]+$")


def esquema_y_patrones(entrada, operacion):
    """Valida contra el modelo de botocore. Devuelve (fallas, ids_del_asistente)."""
    try:
        import botocore.session
        from botocore.validate import ParamValidator
    except ImportError:
        return ["esquema: falta botocore (instala requirements.txt)"], []
    modelo = botocore.session.get_session().get_service_model("quicksight")
    forma = modelo.operation_model(operacion).input_shape
    fallas = []
    r = ParamValidator().validate(entrada, forma)
    if r.has_errors():
        fallas.append("esquema:\n" + r.generate_report())
    asistente, patrones = [], []

    def recorrer(v, sh, ruta):
        t = sh.type_name
        if t == "structure" and isinstance(v, dict):
            for k, x in v.items():
                if k in sh.members:
                    recorrer(x, sh.members[k], f"{ruta}.{k}")
        elif t == "list" and isinstance(v, list):
            for i, x in enumerate(v):
                recorrer(x, sh.member, f"{ruta}[{i}]")
        elif t == "map" and isinstance(v, dict):
            for k, x in v.items():
                recorrer(x, sh.value, f"{ruta}[{k}]")
        elif t == "string" and isinstance(v, str):
            p = sh.metadata.get("pattern")
            if p and not re.fullmatch(p, v):
                (asistente if ID_ASISTENTE.match(v) else patrones).append(f"{ruta} = {v!r} (patrón {p})")

    recorrer(entrada["Definition"], forma.members["Definition"], "Definition")
    if patrones:
        fallas.append("patrones (IDs [\\w-]+, colores #RRGGBB en mayúsculas):\n  " + "\n  ".join(patrones))
    return fallas, asistente


def titulo_visual(cuerpo):
    """Título legible de un visual (PlainText o RichText sin etiquetas), recortado; '' si no tiene."""
    ft = (cuerpo.get("Title") or {}).get("FormatText") or {}
    t = ft.get("PlainText") or re.sub(r"<[^>]+>", " ", ft.get("RichText") or "")
    t = " ".join(t.split())
    return f" «{t[:60]}{'…' if len(t) > 60 else ''}»" if t else ""


def partes_cambiadas(b, n, prefijo="", nivel=2):
    """Claves que difieren entre dos dicts, bajando hasta `nivel` (p. ej. ChartConfiguration.SortConfiguration)."""
    out = []
    for k in sorted(set(b) | set(n)):
        if b.get(k) == n.get(k):
            continue
        if nivel > 1 and isinstance(b.get(k), dict) and isinstance(n.get(k), dict):
            out += partes_cambiadas(b[k], n[k], f"{prefijo}{k}.", nivel - 1)
        else:
            out.append(prefijo + k)
    return out


def _estado(clave, antes, despues):
    return "nuevo" if clave not in antes else "eliminado" if clave not in despues else "modificado"


MARCA = {"nuevo": "+", "nueva": "+", "eliminado": "-", "eliminada": "-", "modificado": "~", "modificada": "~", "movido": ">"}


def alcance(db, dn, permitidas_txt, permitir_global):
    """Qué cambia frente a la línea base, con IDs completos y títulos. Devuelve (líneas, fallas).
    Marcas: + nuevo · - eliminado · ~ modificado · > movido de hoja."""
    lineas, fallas, cuenta = [], [], {}
    sumar = lambda clave: cuenta.__setitem__(clave, cuenta.get(clave, 0) + 1)  # noqa: E731
    hojas_b = {s["SheetId"]: s for s in db.get("Sheets", [])}
    hojas_n = {s["SheetId"]: s for s in dn.get("Sheets", [])}
    nombre = {**{k: v.get("Name") for k, v in hojas_b.items()}, **{k: v.get("Name") for k, v in hojas_n.items()}}
    permitidas = {h.strip() for h in permitidas_txt.split(";" if ";" in permitidas_txt else ",") if h.strip()}
    ids_permitidas = {k for k, n in nombre.items() if n in permitidas or (k in hojas_b and hojas_b[k].get("Name") in permitidas)}
    visual_b = {tipo_y_cuerpo(v)[1]["VisualId"]: (k, v) for k, s in hojas_b.items() for v in s.get("Visuals", [])}
    hoja_de_n = {tipo_y_cuerpo(v)[1]["VisualId"]: k for k, s in hojas_n.items() for v in s.get("Visuals", [])}

    orden = [s["SheetId"] for s in dn.get("Sheets", [])] + [k for k in hojas_b if k not in hojas_n]
    for k in orden:
        if hojas_b.get(k) == hojas_n.get(k):
            continue
        estado = "nueva" if k not in hojas_b else "eliminada" if k not in hojas_n else "modificada"
        sumar(f"hojas {estado}s")
        antes = hojas_b.get(k, {}).get("Name")
        renombre = f" (antes '{antes}')" if estado == "modificada" and antes != nombre.get(k) else ""
        lineas.append(f"{MARCA[estado]} hoja '{nombre.get(k)}'{renombre} [{k}]: {estado}")
        if estado == "modificada":
            for campo in ("Title", "Description", "ContentType"):
                if hojas_b[k].get(campo) != hojas_n[k].get(campo):
                    a, b = (repr(str(x)[:50]) if x else "(vacío)" for x in (hojas_b[k].get(campo), hojas_n[k].get(campo)))
                    lineas.append(f"     ~ {campo}: {a} -> {b}")
        vb = {tipo_y_cuerpo(v)[1]["VisualId"]: v for v in hojas_b.get(k, {}).get("Visuals", [])}
        vn = {tipo_y_cuerpo(v)[1]["VisualId"]: v for v in hojas_n.get(k, {}).get("Visuals", [])}
        for vid in [i for i in vn if i not in vb] + [i for i in vb if i not in vn] + [i for i in vn if i in vb]:
            if vb.get(vid) == vn.get(vid):
                continue
            w = vn.get(vid) or vb.get(vid)
            tipo, cuerpo = tipo_y_cuerpo(w)
            st = _estado(vid, vb, vn)
            detalle = ""
            if st == "nuevo" and vid in visual_b:
                origen, antes_v = visual_b[vid]
                st, detalle = "movido", f" desde '{nombre.get(origen)}'" + (" y modificado" if antes_v != w else "")
            elif st == "eliminado" and vid in hoja_de_n:
                continue                                   # se informa en la hoja de destino como «movido»
            elif st == "modificado":
                tb, cb = tipo_y_cuerpo(vb[vid])
                cambios = ["tipo " + tb] if tb != tipo else partes_cambiadas(cb, cuerpo)
                detalle = ": " + ", ".join(cambios[:6]) + (f" (+{len(cambios) - 6})" if len(cambios) > 6 else "")
            sumar(f"visuales {st}s")
            lineas.append(f"     {MARCA[st]} visual {vid} ({tipo}){titulo_visual(cuerpo)} {st}{detalle}")
        if estado == "modificada":
            for parte in ("Layouts", "ParameterControls", "FilterControls", "SheetControlLayouts", "TextBoxes", "Images"):
                if hojas_b[k].get(parte) != hojas_n[k].get(parte):
                    lineas.append(f"     ~ {parte}: {len(hojas_b[k].get(parte) or [])} -> {len(hojas_n[k].get(parte) or [])} elemento(s) de primer nivel"
                                  if parte != "Layouts" else "     ~ Layouts: disposición modificada")
        if permitidas and k not in ids_permitidas:
            fallas.append(f"alcance: cambió la hoja '{nombre.get(k)}', fuera de --hojas")
    ob, on = [s["SheetId"] for s in db.get("Sheets", [])], [s["SheetId"] for s in dn.get("Sheets", [])]
    if [k for k in ob if k in on] != [k for k in on if k in ob]:
        lineas.append(f"~ orden de pestañas: {', '.join(nombre.get(k) for k in ob)} -> {', '.join(nombre.get(k) for k in on)}")

    gb = {g["FilterGroupId"]: g for g in db.get("FilterGroups", [])}
    gn = {g["FilterGroupId"]: g for g in dn.get("FilterGroups", [])}
    for gid in sorted(set(gb) | set(gn)):
        if gb.get(gid) == gn.get(gid):
            continue
        g = gn.get(gid) or gb.get(gid)
        hojas_g = {x["SheetId"] for x in g.get("ScopeConfiguration", {}).get("SelectedSheets", {}).get("SheetVisualScopingConfigurations", [])}
        columnas = sorted({n["ColumnName"] for _, n in nodos(g.get("Filters", [])) if isinstance(n.get("ColumnName"), str)})
        st = _estado(gid, gb, gn)
        sumar(f"filtros {st}s")
        lineas.append(f"{MARCA[st]} filtro {gid} (columna {', '.join(columnas) or '?'}): {st}"
                      f" (hojas: {', '.join(sorted(nombre.get(h) or h for h in hojas_g)) or 'todas'})")
        if permitidas and not permitir_global and (not hojas_g or not hojas_g <= ids_permitidas):
            fallas.append(f"alcance: el filtro {gid} afecta hojas fuera de --hojas")

    pb = {next(iter(p.values()))["Name"]: p for p in db.get("ParameterDeclarations", [])}
    pn = {next(iter(p.values()))["Name"]: p for p in dn.get("ParameterDeclarations", [])}
    for n in sorted(set(pb) | set(pn)):
        if pb.get(n) != pn.get(n):
            accion = _estado(n, pb, pn)
            sumar(f"parámetros {accion}s")
            lineas.append(f"{MARCA[accion]} parámetro {n}: {accion}")
            if accion != "nuevo" and permitidas and not permitir_global:
                fallas.append(f"alcance: parámetro existente {n} {accion} (usa --global si es a propósito)")

    cb = {c.get("Name"): c for c in db.get("CalculatedFields", []) or []}
    cn = {c.get("Name"): c for c in dn.get("CalculatedFields", []) or []}
    for n in sorted(set(cb) | set(cn), key=str):
        if cb.get(n) != cn.get(n):
            st = _estado(n, cb, cn)
            sumar(f"campos calculados {st}s")
            lineas.append(f"{MARCA[st]} campo calculado '{n}': {st}")
    for parte in ("CalculatedFields", "DataSetIdentifierDeclarations", "AnalysisDefaults", "Options", "QueryExecutionOptions"):
        if db.get(parte) != dn.get(parte):
            if parte != "CalculatedFields":
                lineas.append(f"~ {parte}: modificado")
            if permitidas and not permitir_global:
                fallas.append(f"alcance: {parte} cambió (global; usa --global si es a propósito)")
    if cuenta:
        lineas.insert(0, "RESUMEN: " + " · ".join(f"{v} {k}" for k, v in cuenta.items()))
    return lineas, fallas


CAMPOS_ENVIO = ("Name", "ThemeArn", "Definition", "DashboardPublishOptions")


def normalizar(obj, nombre_por_defecto=""):
    """Acepta {Name, ThemeArn, Definition}, la respuesta completa de Describe*Definition o la Definition suelta.
    Devuelve (propuesta, errores): propuesta = solo los campos que se envían a la API."""
    if not isinstance(obj, dict):
        return None, ["El JSON debe ser un objeto {…}, no una lista ni un valor suelto."]
    if "Definition" not in obj and ("Sheets" in obj or "DataSetIdentifierDeclarations" in obj):
        obj = {"Definition": obj}
    if not isinstance(obj.get("Definition"), dict):
        return None, ["Falta «Definition»: usa el archivo que deja «Traer» (definicion.json) o la Definition del panel."]
    p = {k: obj[k] for k in CAMPOS_ENVIO if obj.get(k) not in (None, "", {})}
    p.setdefault("Name", nombre_por_defecto)
    if not p["Name"]:
        return None, ["Falta «Name» (nombre del panel)."]
    return p, []


def leer_texto(texto, nombre_por_defecto=""):
    """JSON en texto → (propuesta, errores). Los errores de sintaxis dicen línea y columna."""
    try:
        obj = json.loads(texto)
    except json.JSONDecodeError as e:
        linea = texto.splitlines()[e.lineno - 1][max(0, e.colno - 40):e.colno + 40] if texto.splitlines() else ""
        return None, [f"JSON mal formado: {e.msg} en la línea {e.lineno}, columna {e.colno}.\n  …{linea}…"]
    return normalizar(obj, nombre_por_defecto)


def validar(propuesta, base=None, hojas="", permitir_global=False, tipo="analisis", estricto=False):
    """Núcleo. tipo: analisis | tablero | nuevo. Devuelve (líneas_informativas, fallas, avisos)."""
    lineas, fallas, avisos = [], [], []
    nuevo = tipo == "nuevo"
    entrada = {"AwsAccountId": "000000000000", "DashboardId" if tipo == "tablero" else "AnalysisId": "x"}
    entrada.update({k: propuesta[k] for k in CAMPOS_ENVIO if k in propuesta and (k != "DashboardPublishOptions" or tipo == "tablero")})
    f, asistente = esquema_y_patrones(entrada, OPERACION[tipo])
    fallas += f

    db = (base or {}).get("Definition")
    clave = lambda m: " | ".join(m.split(" | ")[:2])  # noqa: E731
    previos = {clave(m) for m in reglas(db, None, False)} if db and not nuevo and not estricto else set()
    for m in reglas(propuesta["Definition"], db, nuevo):
        if clave(m) in previos:
            avisos.append("ya existía en la línea base: " + m)
        else:
            fallas.append("regla " + m)

    if db and not nuevo:
        l, fa = alcance(db, propuesta["Definition"], hojas, permitir_global)
        lineas += l or ["sin cambios frente a la línea base"]
        fallas += fa
        if base.get("ThemeArn") != propuesta.get("ThemeArn"):
            lineas.append(f"tema: {base.get('ThemeArn')} -> {propuesta.get('ThemeArn')}")
        if base.get("Name") != propuesta.get("Name"):
            lineas.append(f"nombre: {base.get('Name')!r} -> {propuesta.get('Name')!r}")
    if asistente:
        lineas.append(f"IDs del asistente de IA con '#': {len(asistente)} (se corrigen solos al enviar)")
    return lineas, fallas, avisos


def informe(lineas, fallas, avisos):
    """Texto del resultado, igual en la CLI, en el frontend y en validacion.txt."""
    t = ["CAMBIOS FRENTE A LA LÍNEA BASE:"] + [f"  {x}" for x in lineas] if lineas else []
    t += [f"aviso ({a})" for a in avisos]
    t += ["", "NO APTO PARA ENVIAR"] + [f" - {x}" for x in fallas] if fallas else ["", "APTO PARA ENVIAR"]
    return "\n".join(t)
