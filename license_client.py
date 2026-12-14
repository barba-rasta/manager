#!/usr/bin/env python3
"""Validación de licencias reutilizable en instaladores shell protegidos."""
from __future__ import annotations

import getpass
import ipaddress
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


MAX_KEY_LENGTH = 200
TIMEOUT_SECONDS = 10


class LicenseValidationError(Exception):
    """Error seguro de configuración o comunicación de licencias."""


def _is_loopback(hostname: str) -> bool:
    if hostname.casefold() == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def verification_url(api_url: str) -> str:
    """Construye la ruta de verificación y exige HTTPS fuera del equipo local."""
    value = api_url.strip()
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        # Fuerza la validación del puerto, si se especificó.
        _ = parsed.port
    except ValueError as exc:
        raise LicenseValidationError("La URL del servidor de licencias no es válida.") from exc

    if (
        any(character.isspace() for character in value)
        or parsed.scheme.casefold() not in {"https", "http"}
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise LicenseValidationError("Indica una URL base HTTPS válida para la API de licencias.")
    if parsed.scheme.casefold() != "https" and not _is_loopback(hostname):
        raise LicenseValidationError("La API de licencias debe usar HTTPS; HTTP solo se permite en localhost para pruebas.")

    base_path = parsed.path.rstrip("/")
    endpoint_path = f"{base_path}/v1/license/verify"
    return urlunsplit((parsed.scheme, parsed.netloc, endpoint_path, "", ""))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # No reenviar el cuerpo con la licencia a otro host ni degradar HTTPS.
        return None


def verify_license(api_url: str, license_key: str) -> bool:
    """Consulta la API sin credenciales administrativas ni redirecciones."""
    if not isinstance(license_key, str):
        raise LicenseValidationError("La licencia debe ser texto.")
    key = license_key.strip()
    if not key or len(key) > MAX_KEY_LENGTH or "\n" in key or "\r" in key:
        raise LicenseValidationError("La licencia está vacía o tiene un formato no válido.")

    endpoint = verification_url(api_url)
    body = json.dumps({"key": key}, ensure_ascii=False).encode("utf-8")
    request = Request(
        endpoint,
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    opener = build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            if response.status != 200:
                raise LicenseValidationError("El servidor de licencias respondió con un error.")
            raw = response.read(4097)
    except HTTPError as exc:
        raise LicenseValidationError("El servidor de licencias rechazó la solicitud o no está disponible.") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise LicenseValidationError("No se pudo conectar al servidor de licencias; revisa la URL y la conexión.") from exc

    if len(raw) > 4096:
        raise LicenseValidationError("La respuesta del servidor de licencias es demasiado grande.")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LicenseValidationError("El servidor de licencias devolvió una respuesta no válida.") from exc
    if not isinstance(payload, dict) or type(payload.get("valid")) is not bool:
        raise LicenseValidationError("El servidor de licencias devolvió una respuesta no válida.")
    return payload["valid"]


def _prompt_api_url() -> str:
    prompt = "URL base de la API de licencias (HTTPS): "
    if sys.stdin.isatty():
        return input(prompt).strip()
    try:
        with open("/dev/tty", "r", encoding="utf-8") as terminal_input:
            with open("/dev/tty", "w", encoding="utf-8") as terminal_output:
                terminal_output.write(prompt)
                terminal_output.flush()
            value = terminal_input.readline()
    except OSError as exc:
        raise LicenseValidationError(
            "Falta MANAGER_LICENSE_API_URL; configúrala para una ejecución sin terminal."
        ) from exc
    if not value:
        raise LicenseValidationError("No se recibió la URL del servidor de licencias.")
    return value.rstrip("\r\n").strip()


def _prompt_license_key() -> str:
    if not sys.stdin.isatty():
        try:
            descriptor = os.open("/dev/tty", os.O_RDWR)
            os.close(descriptor)
        except OSError as exc:
            raise LicenseValidationError(
                "Falta MANAGER_LICENSE_KEY; configúrala para una ejecución sin terminal."
            ) from exc
    try:
        return getpass.getpass("Clave de licencia (no se mostrará): ").strip()
    except OSError as exc:
        raise LicenseValidationError("No se pudo leer la clave de licencia de forma segura.") from exc


def main() -> int:
    api_url = os.environ.get("MANAGER_LICENSE_API_URL", "").strip()
    license_key = os.environ.get("MANAGER_LICENSE_KEY", "").strip()

    try:
        if not api_url:
            api_url = _prompt_api_url()
        if not license_key:
            license_key = _prompt_license_key()
        if verify_license(api_url, license_key):
            print("Licencia válida.")
            return 0
        print("Error: la licencia no es válida, expiró o fue revocada.", file=sys.stderr)
        return 1
    except (LicenseValidationError, EOFError, KeyboardInterrupt) as exc:
        if isinstance(exc, KeyboardInterrupt):
            print("\nInstalación cancelada.", file=sys.stderr)
        else:
            print(f"Error de licencia: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
