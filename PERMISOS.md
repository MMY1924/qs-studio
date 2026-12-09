# Permisos a tener presente

Qué acceso necesita QS Studio, qué expone y qué nunca debe subirse al repositorio.

## 1. Acceso a la página local (red)

- El servidor escucha **solo en `127.0.0.1`** (`app/servidor.py`). Solo el computador donde se ejecuta puede abrir la página.
  Otros computadores, aunque estén en la misma red o WiFi, **no pueden conectarse**.
- Cada arranque genera un token aleatorio (`secrets.token_urlsafe`). Toda llamada a la API local debe enviarlo en la
  cabecera `X-Token`; si no coincide, se rechaza. El token cambia cada vez que se reinicia.
- **No cambiar `127.0.0.1` por `0.0.0.0`** ni publicar el puerto (túneles, port forwarding, Docker `-p` abierto):
  cualquiera en la red podría traer y enviar paneles con tus credenciales.

## 2. Permisos IAM en AWS

El usuario o rol con el que te conectas necesita estas acciones. Restringe `Resource` a la cuenta, la región y los IDs
que vayas a usar.

| Acción IAM | Para qué la usa QS Studio |
|---|---|
| `sts:GetCallerIdentity` | Verificar las credenciales y de qué cuenta son (no necesita política) |
| `quicksight:ListAnalyses` / `quicksight:ListDashboards` | Botón «Buscar» |
| `quicksight:DescribeAnalysis` / `quicksight:DescribeDashboard` | Leer estado y versión |
| `quicksight:DescribeAnalysisDefinition` / `quicksight:DescribeDashboardDefinition` | **Traer** el JSON |
| `quicksight:UpdateAnalysis` / `quicksight:UpdateDashboard` | **Enviar** el JSON (y revertir) |
| `quicksight:UpdateDashboardPublishedVersion` | Publicar la versión nueva del tablero |
| `quicksight:PassDataSet` | Requerido por QuickSight al enviar una definición que referencia datasets |

Solo para traer (solo lectura) bastan `List*` y `Describe*`. Las acciones `Update*` son las que modifican paneles:
dalas únicamente a quien debe enviar cambios.

Ejemplo mínimo (reemplaza `<REGION>` y `<CUENTA>`):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "QSStudioLeer",
      "Effect": "Allow",
      "Action": [
        "quicksight:ListAnalyses", "quicksight:ListDashboards",
        "quicksight:DescribeAnalysis", "quicksight:DescribeAnalysisDefinition",
        "quicksight:DescribeDashboard", "quicksight:DescribeDashboardDefinition"
      ],
      "Resource": "*"
    },
    {
      "Sid": "QSStudioEnviar",
      "Effect": "Allow",
      "Action": [
        "quicksight:UpdateAnalysis", "quicksight:UpdateDashboard",
        "quicksight:UpdateDashboardPublishedVersion", "quicksight:PassDataSet"
      ],
      "Resource": [
        "arn:aws:quicksight:<REGION>:<CUENTA>:analysis/*",
        "arn:aws:quicksight:<REGION>:<CUENTA>:dashboard/*",
        "arn:aws:quicksight:<REGION>:<CUENTA>:dataset/*"
      ]
    }
  ]
}
```

## 3. Permisos dentro de QuickSight

IAM no basta: además, el usuario de QuickSight debe tener permiso sobre **cada análisis o tablero** (compartido como
copropietario o con permisos de edición). Sin eso, AWS responde `AccessDeniedException` aunque la política IAM esté bien.

## 4. Protecciones propias del framework

- **`ids_protegidos`**: los IDs de esta lista se pueden traer, pero QS Studio rechaza enviar o revertir contra ellos.
  Úsala para los tableros de producción.
- **Respaldo antes de enviar**: cada envío guarda antes la versión actual en `registros/`, y `revertir_si_falla`
  la restaura si QuickSight responde `FAILED`.

## 5. Credenciales y archivos locales

- QS Studio **nunca guarda credenciales** en la carpeta del proyecto: quedan en memoria o en tu perfil de `~/.aws`.
- Al guardar un perfil escribe en `~/.aws/credentials` y `~/.aws/config` (la primera vez deja una copia `.bak`).
  Esos archivos tienen tus claves: no los copies al proyecto ni los compartas.
- Prefiere las claves **temporales** del portal (`ASIA…`, vencen solas) a las claves fijas (`AKIA…`).

## 6. Qué NUNCA se sube a GitHub

Ya está cubierto por `.gitignore`. Revísalo con `git status` antes de cada commit:

- `config.json`: tu cuenta, perfil e IDs reales.
- `registros/`: definiciones reales traídas de QuickSight (pueden contener nombres de tablas, campos y filtros).
- Cualquier `.env`, `credentials`, `*.pem` o `*.bak`.

Si alguna vez se sube una clave por error: **desactívala en IAM de inmediato**. Borrarla del repositorio no basta,
porque queda en el historial de git.
