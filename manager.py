#!/usr/bin/env python3
"""Interfaz de terminal para administrar claves Manager."""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from key_store import KeyStore
from protect_installer import protect_installer as create_protected_installer


ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def _store() -> KeyStore:
    return KeyStore()


def cmd_generate(days: int) -> int:
    created = _store().generate(days)
    print(f"Clave nueva: {created['key']}")
    print(f"Válida hasta: {created['expires_at']}")
    print("Guárdala ahora: por seguridad no se conserva en texto legible.")
    return 0


def cmd_list() -> int:
    items = _store().list_keys()
    if not items:
        print("Aún no hay claves.")
        return 0
    print(f"{'CLAVE (prefijo)':<20} {'ESTADO':<10} {'EXPIRA (UTC)':<26} CREADA (UTC)")
    print("-" * 82)
    for item in items:
        print(f"{item['key_prefix'] + '…':<20} {item['status']:<10} {item['expires_at']:<26} {item['created_at']}")
    return 0


def cmd_verify(key: str | None) -> int:
    value = key.strip() if key else getpass.getpass("Introduce la clave (no se mostrará): ").strip()
    result = _store().verify(value)
    messages = {
        "active": f"Clave válida hasta {result['expires_at']} (UTC).",
        "expired": f"La clave expiró el {result['expires_at']} (UTC).",
        "revoked": "La clave fue revocada.",
        "invalid": "Clave no encontrada.",
    }
    print(messages[result["status"]])
    return 0 if result["status"] == "active" else 1


def cmd_revoke(key: str | None) -> int:
    value = key.strip() if key else getpass.getpass("Clave que quieres revocar (no se mostrará): ").strip()
    result = _store().revoke(value)
    messages = {
        "revoked": "Clave revocada.",
        "already_revoked": "La clave ya estaba revocada.",
        "not_found": "Clave no encontrada.",
    }
    print(messages[result])
    return 0 if result in {"revoked", "already_revoked"} else 1


def cmd_import_legacy(path: str) -> int:
    result = _store().import_legacy(path)
    print(f"Importación completada: {result['added']} agregadas; {result['skipped']} omitidas o duplicadas.")
    return 0


def cmd_stats() -> int:
    stats = _store().stats()
    print(f"Total: {stats['total']} | Activas: {stats['active']} | Expiradas: {stats['expired']} | Revocadas: {stats['revoked']}")
    return 0


def cmd_backup() -> int:
    path = _store().backup()
    print(f"Respaldo creado: {path}")
    return 0


def cmd_protect_installer(
    installer: str,
    output: str | None = None,
    api_url: str | None = None,
    force: bool = False,
) -> int:
    protected = create_protected_installer(installer, output, api_url=api_url, force=force)
    print(f"Instalador protegido creado: {protected}")
    print("El archivo original quedó intacto; distribuye la copia protegida.")
    return 0


def cmd_protect_installer_prompt() -> int:
    installer = input("Ruta del instalador shell que quieres proteger: ").strip()
    if not installer:
        print("No se indicó un instalador.")
        return 1
    api_url = input("URL base de la API de licencias (opcional; vacía para solicitarla al instalar): ").strip()
    return cmd_protect_installer(installer, api_url=api_url or None)


def cmd_config() -> int:
    data_dir = Path(os.getenv("MANAGER_DATA_DIR", str(Path.home() / ".local" / "share" / "manager"))).expanduser()
    print(f"Datos: {data_dir}")
    print(f"Base de datos: {data_dir / 'keys.sqlite3'}")
    print(f"API: {os.getenv('MANAGER_API_HOST', '127.0.0.1')}:{os.getenv('MANAGER_API_PORT', '2000')}")
    print("Los tokens se leen del archivo .env y no se muestran.")
    return 0


def run_menu() -> int:
    actions = {
        "1": lambda: cmd_generate(30),
        "2": cmd_list,
        "3": lambda: cmd_verify(None),
        "4": lambda: cmd_revoke(None),
        "5": cmd_stats,
        "6": cmd_backup,
        "7": cmd_config,
        "8": cmd_protect_installer_prompt,
    }
    while True:
        print("\nManager — Administrador de claves")
        print("1) Generar clave (30 días)   2) Listar claves   3) Verificar clave")
        print("4) Revocar clave            5) Estadísticas   6) Crear respaldo")
        print("7) Configuración             8) Proteger instalador shell   0) Salir")
        choice = input("Elige una opción: ").strip()
        if choice == "0":
            print("Hasta luego.")
            return 0
        action = actions.get(choice)
        if action is None:
            print("Opción no válida. Elige un número del menú.")
            continue
        try:
            action()
        except (OSError, ValueError) as exc:
            print(f"No se pudo completar la operación: {exc}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Administrador de claves y protección de instaladores shell")
    sub = parser.add_subparsers(dest="command")
    generate = sub.add_parser("generate", help="crear una clave nueva")
    generate.add_argument("--days", type=int, default=30, help="duración (1–3650 días; predeterminado: 30)")
    sub.add_parser("list", help="mostrar prefijos y estados")
    verify = sub.add_parser("verify", help="verificar una clave; se solicita de forma oculta si se omite")
    verify.add_argument("key", nargs="?", help=argparse.SUPPRESS)
    revoke = sub.add_parser("revoke", help="revocar una clave; se solicita de forma oculta si se omite")
    revoke.add_argument("key", nargs="?", help=argparse.SUPPRESS)
    importer = sub.add_parser("import-legacy", help="importar el archivo de texto del administrador Termux anterior")
    importer.add_argument("path", help="ruta al antiguo claves.db (formato clave|fecha|estado)")
    sub.add_parser("stats", help="resumen de claves")
    sub.add_parser("backup", help="crear una copia de seguridad")
    sub.add_parser("config", help="mostrar configuración sin revelar secretos")
    protector = sub.add_parser("protect-installer", help="insertar validación de licencia en una copia de un instalador shell")
    protector.add_argument("installer", help="ruta del instalador shell que quieres proteger")
    protector.add_argument("--output", help="ruta de salida (predeterminada: <nombre>.protected.sh)")
    protector.add_argument("--api-url", help="URL base de la API de licencias; si se omite se solicita al instalar")
    protector.add_argument("--force", action="store_true", help="reemplazar el archivo de salida si ya existe")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command is None:
            return run_menu()
        if args.command == "generate":
            return cmd_generate(args.days)
        if args.command == "list":
            return cmd_list()
        if args.command == "verify":
            return cmd_verify(args.key)
        if args.command == "revoke":
            return cmd_revoke(args.key)
        if args.command == "import-legacy":
            return cmd_import_legacy(args.path)
        if args.command == "stats":
            return cmd_stats()
        if args.command == "backup":
            return cmd_backup()
        if args.command == "config":
            return cmd_config()
        if args.command == "protect-installer":
            return cmd_protect_installer(args.installer, args.output, args.api_url, args.force)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
