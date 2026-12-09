#!/usr/bin/env bash
# perfil.sh [nombre] — pega las credenciales del portal de AWS para CUALQUIER perfil, las verifica y las guarda en ~/.aws.
# Sin perfiles fijos y sin necesitar AWS CLI. Al final ofrece abrir QS Studio.
#   bash perfil.sh            (pregunta el nombre)      bash perfil.sh mi-perfil
exec bash "$(dirname "${BASH_SOURCE[0]}")/iniciar.sh" perfil "$@"
