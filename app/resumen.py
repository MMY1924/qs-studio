"""resumen.py — mapa legible de una definición (hojas, visuales, controles, parámetros, filtros, campos calculados) para
trabajarla con un LLM sin pasarle el JSON entero, y extractos puntuales (una hoja, un visual) por CLI."""
import json
import re


def titulo(b):
    t = (b.get("Title") or {}).get("FormatText") or {}
    txt = t.get("PlainText") or re.sub(r"<[^>]+>", "", t.get("RichText") or "")
    return re.sub(r"\s+", " ", txt).strip()[:90]


def campos_visual(b):
    out = []

    def rec(x):
        if isinstance(x, dict):
            c = x.get("Column")
            if isinstance(c, dict) and "ColumnName" in c and "FieldId" in x:
                out.append(c["ColumnName"])
            for v in x.values():
                rec(v)
        elif isinstance(x, list):
            for v in x:
                rec(v)
    rec((b.get("ChartConfiguration") or {}).get("FieldWells", {}))
    return list(dict.fromkeys(out))


def cuerpo(x):
    t = next(iter(x))
    return t, x[t]


def disposicion(s):
    conf = (s.get("Layouts") or [{}])[0].get("Configuration") or {}
    return next(iter(conf), "-")


def markdown(contenido, meta=None):
    d = contenido.get("Definition", {})
    m = meta or {}
    filtros = {}
    for g in d.get("FilterGroups", []):
        for x in g.get("ScopeConfiguration", {}).get("SelectedSheets", {}).get("SheetVisualScopingConfigurations", []):
            filtros[x["SheetId"]] = filtros.get(x["SheetId"], 0) + 1
    L = [f"# {contenido.get('Name', '(sin nombre)')}", ""]
    if m:
        L += [f"- {m.get('tipo')} `{m.get('recurso_id')}` · registro `{m.get('registro')}` · acción **{m.get('accion')}** · {m.get('fecha')}",
              f"- huella `{m.get('huella')}` · {m.get('hojas')} hojas · {m.get('visuales')} visuales", ""]
    L += ["## Datasets", ""] + [f"- `{x['Identifier']}` → {x['DataSetArn'].split('/')[-1]}" for x in d.get("DataSetIdentifierDeclarations", [])]
    L += ["", "## Hojas", ""]
    for s in d.get("Sheets", []):
        L.append(f"### {s.get('Name')}  (`{s['SheetId']}` · {disposicion(s)} · {filtros.get(s['SheetId'], 0)} filtros)")
        ctr = [f"{cuerpo(c)[1].get('Title', '')} → {cuerpo(c)[1].get('SourceParameterName', '')}" for c in s.get("ParameterControls", [])]
        if ctr:
            L.append("Controles: " + " · ".join(ctr))
        for v in s.get("Visuals", []):
            t, b = cuerpo(v)
            L.append(f"- `{b['VisualId']}` {t} — {titulo(b) or '(sin título)'}" + (f" · campos: {', '.join(campos_visual(b))}" if campos_visual(b) else ""))
        L.append("")
    L += ["## Parámetros", ""]
    for p in d.get("ParameterDeclarations", []):
        t, b = cuerpo(p)
        L.append(f"- `{b['Name']}` ({t.replace('ParameterDeclaration', '')}) por defecto {json.dumps(b.get('DefaultValues', {}), ensure_ascii=False)[:100]}")
    L += ["", f"## Campos calculados ({len(d.get('CalculatedFields', []))})", ""]
    for c in d.get("CalculatedFields", []):
        expr = re.sub(r"\s+", " ", c["Expression"])[:160]
        L.append(f"- `{c['Name']}` ({c['DataSetIdentifier']}) = `{expr}`")
    L += ["", f"Grupos de filtros: {len(d.get('FilterGroups', []))} · archivos estáticos: {len(d.get('StaticFiles', []))}", "",
          "## Cómo editar con un LLM", "",
          "1. Copiar `definicion.json` a un archivo de trabajo y cambiar solo lo necesario (conservar IDs, FieldId y nombres de columna).",
          "2. Para un visual nuevo: copiar uno que funcione, darle VisualId nuevo y agregar su elemento en `Layouts`.",
          "3. Validar y enviar desde QS Studio (o `python qs.py validar <archivo>` y `python qs.py enviar <archivo>`).", ""]
    return "\n".join(L)


def hoja(d, nombre):
    for s in d.get("Sheets", []):
        if nombre and (s["Name"].lower() == nombre.lower() or s["SheetId"].startswith(nombre)):
            return s
    raise KeyError(f"Hoja no encontrada: {nombre!r}. Hojas: {[s['Name'] for s in d.get('Sheets', [])]}")


def visual(d, consulta):
    q = consulta.lower()
    for s in d.get("Sheets", []):
        for v in s.get("Visuals", []):
            b = cuerpo(v)[1]
            if b["VisualId"].lower().startswith(q) or q in titulo(b).lower():
                return s["Name"], v
    raise KeyError(f"Visual no encontrado: {consulta!r} (usa el prefijo del ID o parte del título).")
