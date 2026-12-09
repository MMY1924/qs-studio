"""aws.py — conexión con QuickSight vía boto3 (no hace falta AWS CLI) y errores en lenguaje claro."""
import boto3
import botocore.exceptions as bex
from botocore.config import Config


class Fallo(Exception):
    """Error que se muestra tal cual al usuario (frontend o CLI)."""


PISTAS = {
    "ExpiredTokenException": "Las credenciales vencieron. Vuelve a iniciar sesión (aws sso login --profile <perfil> o tu script de perfil).",
    "ExpiredToken": "Las credenciales vencieron. Vuelve a iniciar sesión con el perfil.",
    "UnrecognizedClientException": "Credenciales inválidas o sin cargar. Revisa el perfil o las credenciales temporales.",
    "InvalidClientTokenId": "Credenciales inválidas. Revisa el perfil o las credenciales temporales.",
    "AccessDeniedException": "El perfil no tiene permiso para esta operación (ver README, sección Permisos).",
    "ResourceNotFoundException": "No existe el recurso: revisa el ID, el tipo (análisis o tablero), la cuenta y la región.",
    "ThrottlingException": "Demasiadas llamadas seguidas: espera un minuto y repite.",
    "ConflictException": "Hay otra actualización en curso: espera a que termine y repite.",
    "InvalidParameterValueException": "La API rechazó un valor de la definición: lee el mensaje; si habla de un campo, corrígelo y valida de nuevo.",
    "UnsupportedUserEditionException": "La edición de QuickSight de la cuenta no admite esta operación.",
    "LimitExceededException": "Se superó un límite de QuickSight (p. ej. tamaño de la definición o número de versiones).",
}


class Conexion:
    """Sesión de boto3 a partir de las variables. Las credenciales temporales (si las hay) solo viven en memoria."""

    def __init__(self, variables, credenciales=None, cliente_qs=None, cliente_sts=None):
        self.v = variables
        self._qs, self._sts = cliente_qs, cliente_sts
        self._cred = credenciales or {}
        self._cuenta = variables.get("cuenta") or ""

    def _sesion(self):
        try:
            if self._cred.get("access_key"):
                return boto3.Session(aws_access_key_id=self._cred["access_key"], aws_secret_access_key=self._cred.get("secret_key"),
                                     aws_session_token=self._cred.get("session_token") or None, region_name=self.v["region"])
            return boto3.Session(profile_name=self.v.get("perfil") or None, region_name=self.v["region"])
        except bex.ProfileNotFound:
            raise Fallo(f"El perfil {self.v.get('perfil')!r} no existe en este equipo (aws configure list-profiles).")

    @property
    def qs(self):
        if self._qs is None:
            self._qs = self._sesion().client("quicksight", config=Config(retries={"max_attempts": 5, "mode": "standard"}))
        return self._qs

    @property
    def sts(self):
        if self._sts is None:
            self._sts = self._sesion().client("sts")
        return self._sts

    @property
    def cuenta(self):
        if not self._cuenta:
            self._cuenta = llamar(self.sts.get_caller_identity)["Account"]
        return self._cuenta

    def identidad(self):
        r = llamar(self.sts.get_caller_identity)
        self._cuenta = self._cuenta or r["Account"]
        return {"cuenta": r["Account"], "arn": r["Arn"]}

    def api(self, operacion, **kw):
        """Llama a quicksight.<operacion> con la cuenta ya puesta."""
        return llamar(getattr(self.qs, operacion), AwsAccountId=self.cuenta, **kw)


def llamar(funcion, **kw):
    try:
        r = funcion(**kw)
    except bex.ClientError as e:
        err = e.response.get("Error", {})
        codigo, msj = err.get("Code", "?"), err.get("Message", str(e))
        texto = f"La API respondió {codigo} en {e.operation_name}: {msj}"
        if codigo in PISTAS:
            texto += f"\nPista: {PISTAS[codigo]}"
        raise Fallo(texto)
    except (bex.NoCredentialsError, bex.PartialCredentialsError):
        raise Fallo("No hay credenciales: elige un perfil de AWS o carga credenciales temporales.")
    except (bex.SSOTokenLoadError, bex.UnauthorizedSSOTokenError, bex.TokenRetrievalError):
        raise Fallo("La sesión SSO venció o no existe: ejecuta  aws sso login --profile <perfil>  y repite.")
    except bex.EndpointConnectionError:
        raise Fallo("No hay conexión con AWS (revisa internet, proxy o la región).")
    except bex.ParamValidationError as e:
        raise Fallo(f"Parámetros no válidos para la API:\n{e}")
    if isinstance(r, dict):
        r.pop("ResponseMetadata", None)
    return r


def perfiles():
    try:
        return sorted(boto3.Session().available_profiles)
    except Exception:  # noqa: BLE001 — sin ~/.aws o con un config roto: se trabaja sin lista
        return []
