#!/usr/bin/env python3
"""QS Studio — traer, validar, enviar y revertir paneles de QuickSight (análisis o tableros) como JSON.

Uso (el primer arranque conviene hacerlo con iniciar.py, que prepara el entorno):
  python qs.py                      pide la sesión de AWS (cuenta, región, perfil, claves y token) y abre el frontend
                                    (--sin-credenciales: abre con el perfil ya guardado, sin preguntar)
  python qs.py perfil [nombre]      solo la sesión de AWS: pide, verifica contra la cuenta y guarda el perfil
  python qs.py config               pregunta todas las variables en la terminal y las guarda
  python qs.py probar | buscar | traer | historial
  python qs.py validar <archivo.json> [--hojas "A;B"] [--global] [--estricto]
  python qs.py enviar  <archivo.json> [--hojas "A;B"] [--global] [--estricto] [--forzar]
  python qs.py rollback [registro]  deshace el último envío (o el indicado) y deja la versión que estaba
  python qs.py restaurar <registro> vuelve a enviar la definición de cualquier registro
  python qs.py comparar <registro> [otro]   diferencias contra la línea base o entre dos registros
  python qs.py ver <hoja|visual> <nombre o ID>   extracto de la línea base, sin leer el JSON entero

Cualquier variable se puede pasar por una sola vez: --tipo tablero --recurso_id <ID> --perfil <perfil> …
Si falta una variable obligatoria, se pregunta (en un script sin terminal, falla y dice cuál falta).
--si: no pide confirmación en enviar, rollback y restaurar (para scripts y tareas programadas).
     Los ids_protegidos siguen bloqueados igual.
"""
import getpass
import json
import os
import re
import sys

RAIZ = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(RAIZ, "app"))

import aws  # noqa: E402
import credenciales as C  # noqa: E402
import resumen  # noqa: E402
import variables as V  # noqa: E402
from operaciones import Operaciones  # noqa: E402

BANDERAS = {"--global", "--estricto", "--forzar", "--no-abrir", "--sin-credenciales", "--si"}
INTERACTIVO = sys.stdin.isatty()


def preguntar(d, actual):
    """Pregunta una variable mostrando su ayuda y el valor actual. Enter = conservar."""
    extra = ""
    if d["tipo"] == "opciones":
        extra = " [" + " | ".join(o[0] for o in d["opciones"]) + "]"
    elif d["tipo"] == "si_no":
        extra = " [si | no]"
        actual = "si" if actual else "no"
    elif d["nombre"] == "perfil":
        ps = aws.perfiles()
        extra = f" [{', '.join(ps)}]" if ps else " (no hay perfiles: usa  python qs.py perfil)"
    print(f"\n{d['etiqueta']}{extra}\n  {d['ayuda']}")
    r = input(f"  valor [{actual}]: ").strip()
    return r if r else actual


def config_interactiva(valores, todas=True):
    while True:
        for d in V.VARIABLES:
            if todas or (d["obligatoria"] and valores.get(d["nombre"]) in ("", None)):
                valores[d["nombre"]] = preguntar(d, valores.get(d["nombre"], d["defecto"]))
        v, errores = V.normalizar(valores)
        if not errores:
            V.guardar(v)
            print(f"\nVariables guardadas en {V.ARCHIVO}")
            return v
        print("\nCorrige:\n - " + "\n - ".join(errores))
        todas = False
        valores = {**valores, **{e.split(":")[0]: "" for e in errores}}
        for d in V.VARIABLES:                                 # vuelve a preguntar las que fallaron
            if any(e.startswith(d["etiqueta"]) for e in errores):
                valores[d["nombre"]] = preguntar(d, "")


ETIQUETAS = {"access_key": "AWS_ACCESS_KEY_ID", "secret_key": "AWS_SECRET_ACCESS_KEY", "session_token": "AWS_SESSION_TOKEN"}


def pedir(texto, defecto, patron=None):
    while True:
        r = input(f"{texto} [{defecto}]: " if defecto else f"{texto}: ").strip() or defecto
        if r and (not patron or re.fullmatch(patron, r)):
            return r
        print("  Valor no válido, repite.")


def pedir_claves():
    """Lee las claves pegadas (bloque completo o una por una) sin mostrarlas."""
    print("\nPega las credenciales del portal de AWS (Access keys): el bloque completo o una por una.\n"
          "No se muestran en pantalla.")
    cred = {}
    while C.faltan(cred):
        cred = C.leer(getpass.getpass(f"{ETIQUETAS[C.faltan(cred)[0]]}: "), cred)
    if not cred.get("session_token") and not cred["access_key"].startswith("AKIA"):
        t = getpass.getpass("AWS_SESSION_TOKEN (Enter si tu clave es fija): ")
        cred = C.leer(t, cred) if t.strip() else cred
    return cred


def iniciar_sesion(perfil=None):
    """Lo primero en cada arranque: cuenta, región, perfil y claves. Verifica con AWS que las claves sean de ESA cuenta
    y las guarda en ~/.aws. Si la cuenta cambió, borra el ID y los protegidos de la cuenta anterior. Devuelve True si quedó."""
    valores = V.cargar()
    print("\n=== QS Studio · inicio de sesión en AWS ===  (Enter = valor entre corchetes · Ctrl+C = salir)\n")
    try:
        cuenta = pedir("Cuenta de AWS (12 dígitos)", valores.get("cuenta"), r"\d{12}")
        region = pedir("Región de QuickSight", valores.get("region") or "us-east-1", V.POR_NOMBRE["region"]["patron"])
        previo = valores.get("perfil") if valores.get("cuenta") == cuenta else ""
        perfil = perfil or pedir("Nombre del perfil donde guardarlas", previo or f"qs-{cuenta}", r"[\w.\-@]+")
        for intento in range(3):
            cred = pedir_claves()
            try:
                ident = C.verificar(cred, region)
            except ValueError as e:
                print(f"\n{e}")
                continue
            if ident["cuenta"] != cuenta:
                print(f"\nEstas credenciales son de la cuenta {ident['cuenta']}, no de {cuenta}. Pega las de {cuenta}.")
                continue
            break
        else:
            print("\nTres intentos sin credenciales válidas. No se guardó nada.")
            return False
    except (EOFError, KeyboardInterrupt):
        print("\nCancelado. No se guardó nada.")
        return False
    rutas = C.guardar_perfil(perfil, cred, region)
    if valores.get("cuenta") and valores["cuenta"] != cuenta:
        print(f"Cuenta nueva: se borran el ID y los IDs protegidos de la cuenta {valores['cuenta']} (elígelos con «Buscar IDs»).")
        valores.update(recurso_id="", ids_protegidos="")
    valores.update(perfil=perfil, region=region, cuenta=cuenta)
    V.guardar(valores)
    print(f"\nSesión lista: perfil {perfil} → cuenta {cuenta} · {ident['rol']}\nGuardado en: {', '.join(rutas)}\n")
    return True


def cmd_perfil(args):
    """Solo inicia sesión (pide cuenta, región, perfil y claves) y ofrece abrir QS Studio."""
    if not iniciar_sesion(args[0] if args else None):
        return 1
    if input("¿Abrir QS Studio ahora? (si/no) [si]: ").strip().lower() in ("", "si", "s", "sí"):
        import servidor
        servidor.servir()
    return 0


def separar(argv):
    """--variable valor → variables; banderas; posicionales."""
    vars_cli, banderas, pos, opciones, i = {}, set(), [], {}, 0
    while i < len(argv):
        a = argv[i]
        if a in BANDERAS:
            banderas.add(a)
        elif a.startswith("--") and i + 1 < len(argv):
            nombre = a[2:].replace("-", "_")
            (vars_cli if nombre in V.POR_NOMBRE else opciones)[nombre] = argv[i + 1]
            i += 1
        else:
            pos.append(a)
        i += 1
    return vars_cli, banderas, pos, opciones


def leer_archivo(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        raise aws.Fallo(f"No existe {ruta}.")


def confirmar(texto, si=False):
    if si:
        print(f"{texto} → sí (--si)")
        return
    if not INTERACTIVO:
        raise aws.Fallo("Sin terminal no se puede confirmar. Agrega --si para ejecutarlo desde un script.")
    if input(f"{texto} (escribe 'si'): ").strip().lower() != "si":
        raise aws.Fallo("Cancelado. Nada cambió.")


def imprimir(r):
    print(json.dumps(r, ensure_ascii=False, indent=2, default=str))


def main(argv):
    if argv and argv[0] in ("-h", "--help", "ayuda"):
        print(__doc__)
        return 0
    cmd = argv[0] if argv and not argv[0].startswith("--") else "web"
    resto = argv[1:] if argv and not argv[0].startswith("--") else argv
    if cmd == "perfil":
        return cmd_perfil(resto)
    vars_cli, banderas, pos, opc = separar(resto)
    valores = {**V.cargar(), **vars_cli}
    if cmd == "web":
        if "--sin-credenciales" not in banderas and not iniciar_sesion():   # siempre lo primero: la sesión de AWS
            return 1
        valores = {**V.cargar(), **vars_cli}
        if vars_cli:
            V.guardar(valores)
        import servidor
        servidor.servir(abrir="--no-abrir" not in banderas)
        return 0
    if cmd == "config":
        config_interactiva(valores)
        return 0
    si = "--si" in banderas
    if V.normalizar(valores)[1]:
        if not INTERACTIVO:
            print("ERROR: faltan o no son válidas algunas variables (pásalas con --nombre valor o usa config.json):\n - "
                  + "\n - ".join(V.normalizar(valores)[1]))
            return 1
        print("Faltan o no son válidas algunas variables:")
        valores = config_interactiva(valores, todas=False)
    try:
        o = Operaciones(valores)
        hojas, glob, estricto = opc.get("hojas", ""), "--global" in banderas, "--estricto" in banderas
        if cmd == "probar":
            imprimir(o.probar())
        elif cmd == "buscar":
            for x in o.buscar():
                print(f"{x['id']}  {x['actualizado'][:19]}  {x['nombre']}")
        elif cmd == "traer":
            m = o.traer()
            print(f"Línea base: {o.reg.linea_base}\nMapa para el LLM: {m['ruta']}/resumen.md")
        elif cmd == "historial":
            for m in o.reg.historial():
                marca = " ← revertido" if m.get("revertido_por") else ""
                print(f"{m['registro']:40} {m.get('resultado', ''):9} huella {m['huella']} · {m['hojas']} hojas · {m['visuales']} visuales{marca}")
        elif cmd == "validar":
            r = o.validar(leer_archivo(pos[0]), hojas, glob, estricto)
            print(r["informe"])
            return 0 if r["apto"] else 1
        elif cmd == "enviar":
            texto = leer_archivo(pos[0])
            r = o.validar(texto, hojas, glob, estricto)
            print(r["informe"])
            if not r["apto"]:
                return 1
            confirmar(f"\n¿Enviar {os.path.basename(pos[0])} al {o.v['tipo']} {o.v['recurso_id']}?", si)
            m = o.enviar(texto, hojas, glob, estricto, "--forzar" in banderas)
            print(f"Registro: {m['ruta']}\nPara deshacerlo: python qs.py rollback")
        elif cmd == "rollback":
            confirmar(f"¿Deshacer {'el envío ' + pos[0] if pos else 'el último envío'} en {o.v['tipo']} {o.v['recurso_id']}?", si)
            print(f"Registro: {o.rollback(pos[0] if pos else None)['ruta']}")
        elif cmd == "restaurar":
            confirmar(f"¿Volver a enviar la definición de {pos[0]}?", si)
            print(f"Registro: {o.restaurar(pos[0])['ruta']}")
        elif cmd == "comparar":
            print("\n".join(o.comparar(pos[0], pos[1] if len(pos) > 1 else None)))
        elif cmd == "ver":
            base = o.reg.base() or {}
            d = base.get("Definition") or {}
            if not pos:
                print(resumen.markdown(base))
            elif pos[0] == "hoja":
                s = resumen.hoja(d, pos[1])
                print(json.dumps({k: s[k] for k in s if k != "Visuals"}, ensure_ascii=False, indent=1)[:4000])
                for v in s.get("Visuals", []):
                    t, b = resumen.cuerpo(v)
                    print(f"  {b['VisualId']} {t} · {resumen.titulo(b)} · {', '.join(resumen.campos_visual(b))}")
            elif pos[0] == "visual":
                hoja, v = resumen.visual(d, pos[1])
                print(f"// hoja '{hoja}'\n" + json.dumps(v, ensure_ascii=False, indent=1))
        else:
            print(__doc__)
            return 1
    except aws.Fallo as e:
        print(f"ERROR: {e}")
        return 1
    except (KeyError, IndexError) as e:
        print(f"ERROR: {e}  (ver: python qs.py ayuda)")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
