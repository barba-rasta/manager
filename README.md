# Manager — administrador de claves

Herramienta ligera para crear, verificar, listar y revocar claves de acceso. Incluye menú de terminal, una API HTTP opcional y un bot administrativo de Telegram opcional. La base de datos es local y SQLite.

## Instalación rápida

En Linux o Termux con Python 3.10 o posterior, descomprime el proyecto y ejecuta:

```bash
bash install.sh
bash manager.sh
```

El instalador prepara un entorno virtual y crea `.env` con un token API aleatorio. No imprime ese token. La base de datos se guarda por defecto en `~/.local/share/manager/keys.sqlite3`, fuera de la carpeta del proyecto.

El menú permite generar una clave de 30 días, listar prefijos y estados, verificar o revocar una clave, consultar estadísticas y crear un respaldo. También puedes usar comandos directos:

```bash
bash manager.sh generate --days 30
bash manager.sh list
bash manager.sh verify      # solicita la clave sin mostrarla
bash manager.sh revoke      # solicita la clave sin mostrarla
bash manager.sh stats
bash manager.sh backup
bash validador.sh           # verificador interactivo sin eco de la clave
```

Una clave completa se muestra únicamente al generarla. La base de datos conserva su hash, no el texto de la clave; por eso no es posible recuperar claves ya generadas. El listado muestra solo prefijos.

## Importar claves existentes de Termux

El nuevo almacenamiento no modifica ni borra el archivo antiguo. Si quieres conservar sus claves, impórtalas una vez indicando la ruta antigua, por ejemplo:

```bash
bash manager.sh import-legacy "$HOME/.generador-claves/claves.db"
```

La importación acepta líneas `clave|AAAA-MM-DD|estado`, guarda solo hashes y puede repetirse sin duplicar registros. Las fechas antiguas se interpretan como válidas hasta el final del día indicado (UTC). Conserva aparte una copia del archivo original hasta verificar la importación. Las claves antiguas de ocho caracteres hexadecimales tienen menor entropía; renúevalas por claves nuevas después de la transición.

## API opcional

Inicia el servicio local con:

```bash
.venv/bin/python server_api.py
```

Por defecto escucha en `127.0.0.1:2000`. Las rutas de administración requieren `Authorization: Bearer <MANAGER_API_TOKEN>`:

- `GET /health` — estado básico del servicio.
- `POST /v1/keys` — crea una clave. JSON opcional: `{"expires_in_days": 30}`.
- `POST /v1/keys/verify` — verifica una clave. JSON: `{"key": "ADM-…"}`.
- `DELETE /v1/keys` — revoca una clave. JSON: `{"key": "ADM-…"}`.

Las claves viajan en el cuerpo JSON, no en la URL. Si se cambia `MANAGER_API_HOST` para aceptar conexiones externas, publica el servicio únicamente detrás de un proxy inverso con HTTPS y un cortafuegos adecuado. No uses el servidor de desarrollo Flask como servidor de producción.

## Bot de Telegram opcional

El bot usa la misma base de datos local y permite generar, listar, verificar, revocar y respaldar claves. Configura `TELEGRAM_TOKEN` y `MANAGER_ADMIN_ID` en `.env`, y después ejecútalo con:

```bash
.venv/bin/python bot.py
```

El ID de administrador es el ID numérico de Telegram autorizado para operar el bot. Las demás cuentas reciben acceso denegado. No habilites el bot hasta configurar ambos valores.

## Configuración y seguridad

- No subas `.env`, la base de datos, los respaldos ni registros. Ya están excluidos por `.gitignore`.
- `.env.example` solo es una plantilla; reemplaza el marcador de `MANAGER_API_TOKEN` antes de iniciar la API.
- Si una credencial aparece en un archivo, historial, chat o repositorio, considérala comprometida: revócala en el proveedor y crea otra. Nunca reutilices una credencial publicada.
- El administrador no instala Apache, MongoDB, Redis ni otros servicios del sistema; su propósito es exclusivamente gestionar claves.

## Pruebas

Con las dependencias instaladas:

```bash
.venv/bin/python -m unittest discover -s tests -v
```
