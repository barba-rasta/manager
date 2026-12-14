# Cambios preparados para revisión

## Novedad de esta versión

- Manager ya no pide licencia al instalarse; `install.sh` instala la herramienta para que pueda usarse como protector.
- El menú y el comando `protect-installer` reciben la ruta que el usuario elija y crean una copia del instalador shell con el gate de licencia insertado antes de su contenido original. El archivo fuente permanece intacto.
- La copia protegida es autocontenida: lleva el cliente de validación embebido, consulta `POST /v1/license/verify` y continúa con el cuerpo original solo si la licencia está activa.
- La URL de API puede fijarse al generar la copia (`--api-url`) o pedirse al ejecutar el instalador. Para automatización acepta `MANAGER_LICENSE_API_URL` y `MANAGER_LICENSE_KEY` en el entorno.
- Admite instaladores de texto con shebang `bash`, `sh`, `dash`, `ksh` o `zsh`; requiere `python3` en el equipo que los ejecute. No procesa binarios, MSI/EXE ni instaladores Python.
- `server_api.py` ofrece la ruta pública de verificación, que solo responde si la licencia es válida; las rutas administrativas conservan autenticación Bearer. Para uso remoto, el API debe publicarse detrás de HTTPS.

## Resto del proyecto

- Gestor de claves con SQLite persistente, generación criptográfica, expiración UTC y almacenamiento de hashes.
- CLI y menú para generar, listar, verificar, revocar, consultar estadísticas y crear respaldos.
- Bot administrativo de Telegram protegido por una allowlist.
- Importación idempotente de claves del antiguo administrador de Termux.
- Guía en español, plantilla de configuración y exclusiones de archivos privados.

## Archivos incluidos (16)

1. `.env.example` — plantilla sin credenciales reales.
2. `.gitignore` — excluye configuración, bases de datos, respaldos, entornos y archivos generados.
3. `CAMBIOS.md` — resumen para revisión.
4. `README.md` — instalación, protección de instaladores, comandos, API, bot y migración.
5. `bot.py` — bot administrativo único.
6. `install.sh` — instalador de Manager sin gate de licencia.
7. `key_store.py` — almacenamiento SQLite, generación, validación, revocación, importación y respaldo.
8. `license_client.py` — cliente HTTPS embebido en copias protegidas.
9. `manager.py` — menú y CLI, incluido `protect-installer`.
10. `manager.sh` — lanzador del administrador.
11. `protect_installer.py` — inserta el gate en una copia del instalador shell elegido.
12. `requirements.txt` — dependencias.
13. `server_api.py` — API administrativa y ruta pública de verificación.
14. `telegram_bot.py` — lanzador compatible hacia el bot único.
15. `tests/test_manager.py` — 21 pruebas automatizadas, con ejecución de instaladores protegidos frente a claves válidas e inválidas.
16. `validador.sh` — verificador interactivo.

El paquete de revisión no contiene `.env`, tokens, bases de datos, respaldos, entornos virtuales ni datos de usuario. No se hizo commit ni se publicó esta versión.
