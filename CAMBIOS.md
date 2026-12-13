# Cambios preparados para revisión

## Qué cambia

- Se reemplaza el gestor de claves volátil y frágil por una aplicación con base SQLite persistente, claves aleatorias criptográficamente seguras, expiración UTC y almacenamiento de hashes.
- Se añade una interfaz de terminal con menú y comandos directos para generar, listar, verificar, revocar, consultar estadísticas y crear respaldos. Verificación y revocación solicitan la clave sin mostrarla.
- Se repara el instalador que estaba vacío; crea un entorno virtual, instala dependencias y genera una configuración local con permisos privados.
- La API ahora exige token Bearer en operaciones administrativas, escucha en localhost por defecto y no pone claves en las URL.
- Se conserva un solo bot de Telegram, protegido por una allowlist de administrador y con credenciales leídas desde `.env`.
- Se añade importación opcional del antiguo archivo de texto de Termux, idempotente y sin guardar los valores importados en claro.
- Se incluyen guía en español, plantilla de configuración, exclusiones de archivos privados y 10 pruebas automatizadas.

## Archivos incluidos (14)

1. `.env.example` — plantilla sin credenciales reales.
2. `.gitignore` — excluye configuración, bases de datos, respaldos, entornos y archivos generados.
3. `CAMBIOS.md` — resumen y esta lista de revisión.
4. `README.md` — instalación, comandos, API, bot y migración.
5. `bot.py` — bot administrativo único.
6. `install.sh` — instalador funcional.
7. `key_store.py` — almacenamiento SQLite, generación, validación, revocación, importación y respaldo.
8. `manager.py` — menú y CLI.
9. `manager.sh` — lanzador del administrador.
10. `requirements.txt` — dependencias.
11. `server_api.py` — API protegida.
12. `telegram_bot.py` — lanzador compatible hacia el bot único.
13. `tests/test_manager.py` — pruebas automatizadas.
14. `validador.sh` — verificador interactivo.

El paquete de revisión no contiene `.env`, tokens, bases de datos, respaldos ni datos de usuario. El bot queda desactivado hasta que se configuren sus credenciales localmente.
