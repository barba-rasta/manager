#!/usr/bin/env python3
"""API HTTP autenticada para generar, verificar y revocar claves."""
from __future__ import annotations

import hmac
import os
from functools import wraps
from pathlib import Path
from typing import Callable, TypeVar

from dotenv import load_dotenv
from flask import Flask, jsonify, request

from key_store import KeyStore


ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
F = TypeVar("F", bound=Callable)


def create_app(store: KeyStore | None = None, api_token: str | None = None) -> Flask:
    token = api_token if api_token is not None else os.getenv("MANAGER_API_TOKEN", "")
    if not token:
        raise RuntimeError("Configura MANAGER_API_TOKEN en .env antes de iniciar la API.")
    key_store = store or KeyStore()
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024

    def require_auth(function: F) -> F:
        @wraps(function)
        def wrapped(*args, **kwargs):
            scheme, _, supplied = request.headers.get("Authorization", "").partition(" ")
            if scheme.lower() != "bearer" or not hmac.compare_digest(
                supplied.encode("utf-8"), token.encode("utf-8")
            ):
                return jsonify({"error": "No autorizado"}), 401
            return function(*args, **kwargs)
        return wrapped  # type: ignore[return-value]

    def json_object():
        payload = request.get_json(silent=True)
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            return None
        return payload

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"})

    @app.post("/v1/license/verify")
    def verify_license():
        """Verifica una licencia para instaladores sin revelar su estado detallado."""
        payload = json_object()
        if payload is None or not isinstance(payload.get("key"), str) or not payload["key"].strip():
            return jsonify({"error": "Incluye key como texto en el cuerpo JSON."}), 400
        result = key_store.verify(payload["key"])
        return jsonify({"valid": result["status"] == "active"})

    @app.post("/v1/keys")
    @require_auth
    def generate_key():
        payload = json_object()
        if payload is None:
            return jsonify({"error": "El cuerpo debe ser un objeto JSON."}), 400
        days = payload.get("expires_in_days", 30)
        if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= 3650:
            return jsonify({"error": "expires_in_days debe ser un entero entre 1 y 3650."}), 400
        try:
            created = key_store.generate(days)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"key": created["key"], "expires_at": created["expires_at"]}), 201

    @app.post("/v1/keys/verify")
    @require_auth
    def verify_key():
        payload = json_object()
        if payload is None or not isinstance(payload.get("key"), str) or not payload["key"].strip():
            return jsonify({"error": "Incluye key como texto en el cuerpo JSON."}), 400
        result = key_store.verify(payload["key"])
        if result["status"] != "active":
            return jsonify({"valid": False, "status": result["status"]}), 404
        return jsonify({"valid": True, "status": "active", "expires_at": result["expires_at"]})

    @app.delete("/v1/keys")
    @require_auth
    def revoke_key():
        payload = json_object()
        if payload is None or not isinstance(payload.get("key"), str) or not payload["key"].strip():
            return jsonify({"error": "Incluye key como texto en el cuerpo JSON."}), 400
        result = key_store.revoke(payload["key"])
        if result == "not_found":
            return jsonify({"error": "Clave no encontrada."}), 404
        return jsonify({"status": result})

    return app


def main() -> None:
    host = os.getenv("MANAGER_API_HOST", "127.0.0.1")
    try:
        port = int(os.getenv("MANAGER_API_PORT", "2000"))
    except ValueError as exc:
        raise SystemExit("MANAGER_API_PORT debe ser un número entre 1 y 65535.") from exc
    if not 1 <= port <= 65535:
        raise SystemExit("MANAGER_API_PORT debe ser un número entre 1 y 65535.")
    app = create_app()
    print(f"API disponible en http://{host}:{port} (modo debug desactivado)")
    if host not in {"127.0.0.1", "localhost", "::1"}:
        print("Aviso: para exponerla fuera del equipo usa HTTPS mediante un proxy inverso.")
    app.run(host=host, port=port, debug=False)


if __name__ == "__main__":
    main()
