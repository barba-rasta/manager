"""Inserta un gate de licencia en una copia de un instalador shell."""
from __future__ import annotations

import os
import secrets
import shlex
import stat
import tempfile
from pathlib import Path

from license_client import verification_url


GATE_MARKER = "# MANAGER_LICENSE_GATE: v1"
SHELL_NAMES = {"bash", "sh", "dash", "ksh", "zsh"}


def _check_shell_installer(raw: bytes, source: Path) -> tuple[bytes, bytes, bytes]:
    if b"\x00" in raw:
        raise ValueError("El archivo contiene bytes nulos; solo se admiten instaladores shell de texto.")
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("El instalador debe ser un archivo de texto UTF-8.") from exc
    if GATE_MARKER.encode("ascii") in raw:
        raise ValueError("El instalador ya contiene un gate de licencia Manager.")

    first_end = raw.find(b"\n")
    if first_end < 0:
        shebang = raw + b"\n"
        body = b""
        newline = b"\n"
    else:
        shebang = raw[: first_end + 1]
        body = raw[first_end + 1 :]
        newline = b"\r\n" if shebang.endswith(b"\r\n") else b"\n"

    shebang_text = shebang.rstrip(b"\r\n").decode("utf-8")
    if not shebang_text.startswith("#!"):
        raise ValueError(f"{source} debe comenzar con un shebang de shell, por ejemplo #!/usr/bin/env bash.")
    try:
        tokens = shlex.split(shebang_text[2:].strip())
    except ValueError as exc:
        raise ValueError("El shebang del instalador no se pudo interpretar.") from exc
    runtimes = {Path(token).name for token in tokens}
    if not (runtimes & SHELL_NAMES):
        raise ValueError("Solo se admiten instaladores cuyo shebang use bash, sh, dash, ksh o zsh.")
    return shebang, body, newline


def _license_gate(api_url: str | None, newline: bytes) -> bytes:
    if api_url:
        verification_url(api_url)

    client_path = Path(__file__).with_name("license_client.py")
    client_source = client_path.read_text(encoding="utf-8").rstrip("\n")
    delimiter = f"__MANAGER_LICENSE_{secrets.token_hex(16).upper()}__"
    while delimiter in client_source.splitlines():
        delimiter = f"__MANAGER_LICENSE_{secrets.token_hex(16).upper()}__"

    lines: list[str] = [GATE_MARKER]
    if api_url:
        lines.extend(
            [
                'if [ -z "${MANAGER_LICENSE_API_URL:-}" ]; then',
                f"  MANAGER_LICENSE_API_URL={shlex.quote(api_url)}",
                "  export MANAGER_LICENSE_API_URL",
                "fi",
            ]
        )
    lines.extend(
        [
            f"if python3 - <<'{delimiter}'",
            client_source,
            delimiter,
            "then",
            "  :",
            "else",
            "  printf '%s\\n' 'Instalación detenida: se requiere una licencia válida.' >&2",
            "  exit 1",
            "fi",
            "",
        ]
    )
    normalized_source = client_source.replace("\r\n", "\n").replace("\n", newline.decode("ascii"))
    lines[lines.index(client_source)] = normalized_source
    return newline.join(line.encode("utf-8") for line in lines)


def protect_installer(
    installer_path: str | Path,
    output_path: str | Path | None = None,
    *,
    api_url: str | None = None,
    force: bool = False,
) -> Path:
    """Crea una copia protegida, sin modificar el instalador original."""
    source = Path(installer_path).expanduser().resolve(strict=True)
    if not source.is_file():
        raise ValueError("La ruta elegida no es un archivo regular.")
    raw = source.read_bytes()
    shebang, body, newline = _check_shell_installer(raw, source)

    if output_path is None:
        suffix = source.suffix or ".sh"
        output = source.with_name(f"{source.stem}.protected{suffix}")
    else:
        output = Path(output_path).expanduser().absolute()
    if output.resolve(strict=False) == source:
        raise ValueError("El archivo de salida debe ser distinto del original.")
    if not output.parent.is_dir():
        raise FileNotFoundError(f"No existe la carpeta de salida: {output.parent}")
    if output.exists() and not force:
        raise FileExistsError(f"Ya existe {output}; indica --force para reemplazarlo.")

    mode = stat.S_IMODE(source.stat().st_mode) & 0o777
    protected = shebang + _license_gate(api_url, newline) + body
    descriptor, temp_name = tempfile.mkstemp(prefix=f".{output.name}.", dir=output.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(descriptor, "wb") as temporary:
            temporary.write(protected)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.chmod(temp_path, mode)
        if force:
            os.replace(temp_path, output)
        else:
            # Enlace atómico: no pisa una salida que apareció después de la comprobación.
            os.link(temp_path, output)
            temp_path.unlink()
    except Exception:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass
        raise
    return output
