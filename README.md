# QS Studio — QuickSight como código, con frontend

Trae la definición JSON de cualquier panel de QuickSight (análisis o tablero, del más simple al más avanzado), la deja
registrada por ID y fecha para trabajarla con un LLM, la valida y la vuelve a enviar. Cualquier envío se puede revertir
por completo con un rollback.

Incluye:
- validador sin AWS: esquema exacto de la API, estructura y reglas aprendidas de errores reales de QuickSight;
- corrección automática de los IDs que genera el asistente de IA de QuickSight;
- frontend local y CLI con las mismas funciones;
- análisis y tableros;
- registro por ID y fecha, con respaldo antes de cada envío y rollback;
- credenciales pegadas del portal de AWS para cualquier perfil;
- mensajes de error claros, con la causa y cómo corregirla.

Es autónomo y no depende de nada fuera de esta carpeta.

## Empezar desde cero (Linux, macOS o Windows)

Requisitos:
- **Python 3.9 o superior**, desde https://www.python.org/downloads/ (en Windows, marcar «Add python.exe to PATH»);
- internet la primera vez.

No hace falta AWS CLI.

| Sistema | Abrir QS Studio | Pegar credenciales de un perfil |
|---|---|---|
| Linux / macOS | `bash iniciar.sh` (o `python3 iniciar.py`) | `bash perfil.sh [nombre]` |
| Windows | doble clic en `iniciar.bat` (o `py iniciar.py`) | doble clic en `perfil.bat` (o `py iniciar.py perfil`) |

**En cada arranque `iniciar.py` revisa el entorno y repara lo que falte**, sin Docker y sin tocar el Python del sistema:

| Revisa | Si falla |
|---|---|
| Python 3.9 o superior | `iniciar.sh`/`iniciar.bat` lo buscan (`python3`, `python`, `py -3`, `python3.X`); si no hay, se detienen y dan el comando exacto de ese sistema (`winget`, `brew`, `apt`, `dnf`, `pacman`) |
| Archivos del framework completos | Se detiene y dice qué archivo falta |
| Permiso de escritura en la carpeta | Se detiene y sugiere copiarla a una carpeta propia |
| `.venv` existe y funciona | Lo recrea (primera vez, carpeta movida o Python actualizado); si al sistema le falta `venv`, dice el comando exacto: `apt install python3-venv`, `dnf`, `pacman` o python.org |
| Cada paquete de `requirements.txt` con su versión mínima | Lo instala o actualiza dentro de `.venv`; si no hay internet o hay proxy, lo dice y explica `HTTPS_PROXY` |
| boto3 trae la API de QuickSight con las 9 operaciones que usa | Actualiza boto3 |

Si todo está bien, tarda menos de un segundo y no usa internet. `python3 iniciar.py revisar` hace solo esta revisión.

## Instalar en el computador de un colega (un solo comando)

Cada persona lo corre en **su** computador, con **sus** credenciales. No se comparte nada de tu `config.json`.

```bash
git clone <url-del-repo> qs_studio && cd qs_studio
bash iniciar.sh          # Windows: iniciar.bat (o doble clic)
```

Ese único comando busca Python, crea `.venv`, instala las dependencias, verifica la API de QuickSight, pide la cuenta,
la región y las credenciales del portal de AWS y abre QS Studio en el navegador. Las siguientes veces basta con el
mismo comando. Sin git: descargar el ZIP del repositorio, descomprimirlo y ejecutar lo mismo dentro de la carpeta.

### Automatizar (scripts y tareas programadas)

Todos los subcomandos de `qs.py` pasan por el mismo arranque, así que el entorno también se prepara solo:

```bash
bash iniciar.sh traer   --perfil mi-perfil --tipo analisis --recurso_id <ID>
bash iniciar.sh validar cambios.json
bash iniciar.sh enviar  cambios.json --si      # --si: sin pedir confirmación
bash iniciar.sh rollback --si
```

- **`--si`** salta la confirmación de `enviar`, `rollback` y `restaurar`. Los `ids_protegidos` siguen bloqueados.
- **Sin terminal** (cron, CI, Programador de tareas) nunca se queda esperando: si falta una variable o una confirmación,
  termina con código 1 y dice qué falta.
- **Credenciales**: `--perfil <nombre>` usa un perfil de `~/.aws`. Con `perfil` vacío usa la cadena estándar de AWS
  (`AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`/`AWS_SESSION_TOKEN`, `AWS_PROFILE` o el rol de la máquina).
- Código de salida: `0` = bien, `1` = error o validación no apta (útil para encadenar pasos).

## Recorrido completo, comando por comando (Linux/macOS; en Windows, `py` en lugar de `python3`)

```bash
cd /ruta/a/qs_studio
python3 iniciar.py          # Windows: doble clic en iniciar.bat · Linux/macOS: también bash iniciar.sh
```

Cada vez que se ejecuta, **lo primero que pide es la sesión de AWS** (sirve para cualquier cuenta):

1. **Cuenta de AWS** (12 dígitos). Enter = la última usada.
2. **Región** de QuickSight. Enter = la última.
3. **Nombre del perfil** donde guardarlas. Enter = el de esa cuenta, o `qs-<cuenta>` si es nueva.
4. **Claves**: pegar el bloque del portal (Access keys) o, una por una, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` y
   `AWS_SESSION_TOKEN`. No se muestran en pantalla.

Verifica con AWS que las claves sean válidas y **de esa cuenta**; si no, las vuelve a pedir (hasta 3 veces). Las guarda en
`~/.aws` y abre el navegador. Si la cuenta es distinta de la anterior, borra el ID y los IDs protegidos de la otra cuenta.

Atajos:
- `python3 iniciar.py perfil`: solo la sesión, sin abrir el navegador; al final pregunta si abrirlo.
- `python3 iniciar.py --sin-credenciales`: abre con el perfil ya guardado, sin preguntar.

En el navegador, de arriba abajo:

| Paso | Dónde | Qué hacer |
|---|---|---|
| 3 | Conexión y variables | Perfil, región y cuenta ya vienen de la sesión. Elegir **Tipo** y el **ID** (o **Buscar IDs**) → **Guardar variables** → **Probar conexión** |
| 4 | 2 · Traer | **Traer desde QuickSight** → queda en `registros/<tipo>/<ID>/<fecha>_traer/` y pasa a ser la línea base |
| 5 | (fuera del navegador) | Editar `definicion.json` de esa carpeta (a mano, con un LLM usando `resumen.md`, o con un script) y guardarlo como otro archivo |
| 6 | 3 · Validar y enviar | Arrastrar el archivo editado → **Validar** → si dice APTO, **Enviar a QuickSight** → escribir los 8 primeros caracteres del ID |
| 7 | QuickSight | Análisis: recargar la pestaña (F5). Tablero: ya publicado (si «Publicar al enviar» = Sí) |
| 8 | 4 · Historial y rollback | Si algo quedó mal: **Deshacer último envío (rollback)**, o **Restaurar** sobre cualquier fila |

Lo mismo sin navegador (para scripts o agentes):

```bash
.venv/bin/python qs.py probar                                   # conexión, cuenta, rol y panel
.venv/bin/python qs.py traer                                    # imprime la ruta del registro y de resumen.md
cp registros/analisis/<ID>/linea_base.json propuesta.json       # editar propuesta.json
.venv/bin/python qs.py validar propuesta.json                   # APTO / NO APTO con el detalle
.venv/bin/python qs.py enviar propuesta.json                    # valida otra vez, pide escribir "si", respalda y envía
.venv/bin/python qs.py historial
.venv/bin/python qs.py rollback                                 # deshace el último envío (pide "si")
```

Cuando las credenciales vencen (el portal da claves temporales): cerrar con Ctrl+C y volver a ejecutar `python3 iniciar.py`.
Otro panel: cambiar «Tipo» e «ID» arriba (o `--tipo tablero --recurso_id <ID>` en la CLI) y volver a Traer.

## Credenciales: un solo script para cualquier perfil

`perfil.sh` / `perfil.bat` sirve para cualquier perfil (no hay perfiles fijos):
1. Pregunta el nombre del perfil y la región.
2. Pide pegar las credenciales del portal de AWS («Access keys» → copiar). Acepta:
   - el bloque de macOS/Linux (`export …`), de Windows (`set …`) o de PowerShell (`$Env:…`);
   - el bloque `[cuenta_rol] aws_access_key_id=…`;
   - el JSON de STS;
   - los tres valores sueltos, uno por línea.
3. Las verifica con AWS (STS). Si fallan o vencieron, no guarda nada. Si la cuenta no es la configurada, avisa.
4. Las guarda en `~/.aws/credentials` y `~/.aws/config`. La primera vez deja una copia `.bak` de cada archivo.
5. Ofrece abrir QS Studio con ese perfil ya elegido.

Lo pegado no se muestra en pantalla ni se escribe en ningún archivo de QS Studio.

El frontend tiene lo mismo en **«Pegar credenciales»**:
- sin nombre de perfil, las credenciales quedan solo en memoria mientras QS Studio esté abierto;
- con nombre, se guardan como perfil.

## Variables (arriba en el frontend; las mismas en la CLI)

La lista única está en `app/variables.py`. El frontend dibuja su formulario desde ahí y la CLI pregunta desde ahí. Si
se agrega una variable, aparece en los dos. Se guardan en `config.json`, que no lleva secretos. Hay un ejemplo en
`config.ejemplo.json`.

| Variable | Para qué |
|---|---|
| Perfil de AWS | Perfil de `~/.aws` con permisos de QuickSight. Vacío = credenciales del entorno o pegadas en memoria |
| Región | Donde vive QuickSight |
| Cuenta | 12 dígitos; vacío = se detecta con «Probar conexión» |
| Tipo de panel | `analisis` (donde se edita) o `tablero` (lo que ve el usuario final) |
| ID | El de la URL de la consola (`…/analyses/<ID>` o `…/dashboards/<ID>`); «Buscar IDs» los lista |
| IDs protegidos | Se pueden traer, pero nunca enviar ni revertir contra ellos |
| Publicar al enviar | Solo tableros: publica la versión nueva o la deja creada sin publicar |
| Revertir si falla | Si QuickSight responde FAILED, se reenvía solo el respaldo |
| Carpeta de registros | Dónde queda todo (por defecto `registros/`) |
| Espera máxima | Segundos que espera a que QuickSight termine |

## El ciclo

1. **Traer.** Baja la definición vigente (en un tablero, la versión publicada) y la registra. Pasa a ser la línea base.
2. **Editar** el JSON: a mano, con un LLM o con un script de `transformaciones/`. `resumen.md` es el mapa del panel
   (hojas, visuales con ID y campos, parámetros, campos calculados) para no pasarle al LLM el JSON entero.
3. **Validar.** Se hace sin llamar a AWS:
   - **Forma:** JSON legible y con `Definition`. Si no se puede leer, indica la línea y la columna.
   - **Esquema:** el exacto de `UpdateAnalysis` o `UpdateDashboard`, según el tipo de panel.
   - **Patrones:** IDs y colores.
   - **Estructura** (vale para cualquier panel): IDs duplicados, datasets o parámetros no declarados, elementos de
     disposición que apuntan a objetos inexistentes.
   - **Reglas aprendidas:** alto mínimo, operadores de filtro, formato condicional, acciones, controles, filtros en
     varias hojas (controles `CrossSheet` + `DefaultFilterControlConfiguration`), solapes y archivos estáticos.
   - **Alcance frente a la línea base:** con «Hojas permitidas», falla si cambia otra hoja o algo global.

   Lo que la línea base ya traía mal se informa como aviso y no bloquea.

   El informe empieza con un **RESUMEN** con conteos y lista cada cambio con su ID completo y su título:
   `+` nuevo · `-` eliminado · `~` modificado (dice qué parte: `ChartConfiguration.SortConfiguration`, `Title`…) ·
   `>` movido de hoja. También muestra hojas renombradas, el orden de las pestañas, la columna de cada filtro y los
   campos calculados agregados o quitados. `python qs.py comparar` usa el mismo formato.
4. **Enviar.** Solo se habilita con APTO, y pide escribir los 8 primeros caracteres del ID. Antes de escribir en
   QuickSight:
   - si QuickSight cambió desde la última traída (alguien editó en la consola), se detiene, salvo «forzar»;
   - si la propuesta es idéntica a lo vigente, no envía nada;
   - respalda lo vigente.

   Después:
   - **análisis:** hay que recargar la pestaña de QuickSight (F5) para ver el cambio;
   - **tablero:** se crea una versión nueva y se publica (o no, según la variable).
5. **Rollback.** Desde «Historial y rollback», hay dos formas de volver atrás:
   - **Rollback** deshace el último envío o el que se elija. En un análisis, reenvía el respaldo exacto tomado antes de
     ese envío. En un tablero, vuelve a publicar la versión que estaba (instantáneo, sin crear versiones).
   - **Restaurar** reenvía la definición de cualquier registro (traída, respaldo o envío). Pasa por el validador y respalda
     lo vigente.

   Todo rollback se puede deshacer, porque antes de revertir también se respalda.

## Registros: una carpeta por ID y fecha

```
registros/
  analisis/<ID>/
    linea_base.json                         ← última definición vigente en QuickSight
    2026-12-09_10-15-02_traer/
    2026-12-09_10-40-11_respaldo/           ← lo que había justo antes de enviar
    2026-12-09_10-40-12_envio/              ← lo enviado + validacion.txt + resultado
    2026-12-09_11-02-30_rollback/
  tablero/<ID>/ …
```

Cada carpeta contiene:

| Archivo | Contenido |
|---|---|
| `definicion.json` | `{Name, ThemeArn, Definition[, DashboardPublishOptions]}`: listo para editar o reenviar |
| `meta.json` | Acción, fecha, cuenta, región y huella (SHA-256 de la definición) |
| | Número de hojas y visuales |
| | Versión publicada y versión nueva (tableros) |
| | Resultado, nota y relación con otros registros (`respaldo`, `revierte`, `revertido_por`) |
| `resumen.md` | Mapa del panel para trabajar con un LLM |

## CLI (lo mismo que el frontend, para scripts y agentes)

```bash
python qs.py config                          # pregunta todas las variables y las guarda
python qs.py probar | buscar | traer | historial
python qs.py ver                             # resumen de la línea base
python qs.py ver hoja "Ingreso y matrícula"  # una hoja; también: ver visual <prefijo del ID o parte del título>
python qs.py validar propuesta.json [--hojas "A;B"] [--global] [--estricto]
python qs.py enviar  propuesta.json [--hojas "A;B"] [--global] [--forzar]   # pide escribir "si"
python qs.py rollback [registro]             # pide escribir "si"
python qs.py restaurar <registro>
python qs.py comparar <registro> [otro]      # contra la línea base o entre dos registros
python qs.py traer --tipo tablero --recurso_id <ID>   # cualquier variable se puede pasar una sola vez
```

Si falta una variable obligatoria, la CLI la pregunta. Con la línea base de `registros/<tipo>/<ID>/linea_base.json`
funcionan igual las transformaciones existentes:

```bash
python ../transformaciones/<x>.py registros/analisis/<ID>/linea_base.json propuesta.json
python qs.py enviar propuesta.json --hojas "Hoja que cambia"
```

## Permisos de QuickSight del perfil

| Para | Acciones IAM (`quicksight:`) |
|---|---|
| Probar, traer, buscar | `DescribeAnalysis`, `DescribeAnalysisDefinition`, `DescribeDashboard`, `DescribeDashboardDefinition` |
| | `ListAnalyses`, `ListDashboards` (opcionales: sin ellos, «Buscar» avisa y se escribe el ID a mano) |
| Enviar o revertir un análisis | `UpdateAnalysis` y `PassDataSet` sobre los datasets que usa |
| Enviar o revertir un tablero | `UpdateDashboard`, `UpdateDashboardPublishedVersion`, `PassDataSet` |
| Verificar credenciales | `sts:GetCallerIdentity` (permitido siempre) |

QS Studio no borra nada ni crea o cambia datasets.

## Seguridad

- **Acceso:** el servidor escucha solo en `127.0.0.1`. Cada llamada a su API lleva un token que se genera al arrancar,
  así que otra página abierta en el navegador no puede usarla.
- **Credenciales:** las pegadas viven en memoria o en `~/.aws`; nunca en `config.json`, en los registros ni en la
  bitácora.
- **Git:** `registros/`, `config.json` y `.venv/` están en `.gitignore`. Las definiciones pueden contener nombres
  internos, así que se comparten con criterio.

## Pruebas (sin AWS)

```bash
.venv/bin/python tests/test_validador.py     # 27 pruebas: cada regla con un caso bueno y uno malo, esquema, alcance, formatos
.venv/bin/python tests/test_flujo.py         # 13 pruebas con la API simulada
```

`test_flujo.py` cubre:
- traer, enviar y rollback de un análisis;
- envío y publicación de un tablero, y su rollback a la versión previa;
- los bloqueos: NO APTO, cambio en la consola, propuesta idéntica e ID protegido;
- la reversión automática;
- los seis formatos de credenciales y el guardado del perfil sin AWS CLI.

En Windows se usa `.venv\Scripts\python`.

## Estructura

```
qs_studio/
  iniciar.py · iniciar.sh · iniciar.bat     arranque desde cero (crea .venv e instala requirements)
  perfil.sh · perfil.bat                    pegar credenciales de cualquier perfil
  qs.py                                     CLI y punto de entrada del servidor
  requirements.txt · config.ejemplo.json · .gitignore
  app/  variables.py   lista única de variables (frontend y CLI)
        aws.py         conexión boto3 y errores en lenguaje claro
        credenciales.py  leer lo pegado, verificar con STS, guardar el perfil
        validar.py     validador de estructura (esquema, patrones, reglas, alcance)
        operaciones.py traer · validar · enviar · rollback · restaurar · comparar
        registro.py    carpetas por ID y fecha, línea base, historial
        resumen.py     mapa del panel para el LLM
        servidor.py    servidor local y API del frontend
  web/  index.html · app.js · estilo.css    frontend sin librerías externas (funciona sin internet)
  tests/
```

## Permisos y seguridad

Ver [PERMISOS.md](PERMISOS.md): acceso local (solo 127.0.0.1), permisos IAM y de QuickSight, y qué nunca subir a GitHub.
