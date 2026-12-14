"""Atualização segura do gateway.

Um pacote só é instalado se: (1) o SHA-256 do arquivo baixado confere, e (2) a assinatura
Ed25519 sobre ``versão|sha256`` é válida para a chave pública fixada na instalação
(/etc/m2m-gateway/update_public_key ou variável M2M_UPDATE_PUBLIC_KEY). Sem chave pública
configurada, atualizações remotas são recusadas.
"""
from __future__ import annotations

import base64
import hashlib
import os
import subprocess
import sys
import tempfile

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

KEY_PATH = "/etc/m2m-gateway/update_public_key"


class UpdateError(Exception):
    pass


def public_key() -> Ed25519PublicKey | None:
    raw = os.environ.get("M2M_UPDATE_PUBLIC_KEY")
    if not raw and os.path.exists(KEY_PATH):
        raw = open(KEY_PATH).read().strip()
    if not raw:
        return None
    return Ed25519PublicKey.from_public_bytes(base64.b64decode(raw))


def verify(version: str, sha256: str, signature_b64: str, key: Ed25519PublicKey | None = None) -> None:
    key = key or public_key()
    if key is None:
        raise UpdateError("Chave pública de atualização não configurada no gateway; atualização remota recusada.")
    try:
        key.verify(base64.b64decode(signature_b64), f"{version}|{sha256}".encode())
    except (InvalidSignature, ValueError):
        raise UpdateError("Assinatura do pacote inválida.") from None


def download_and_install(version: str, url: str, sha256: str, signature: str) -> dict:
    verify(version, sha256, signature)
    if not url.startswith("https://"):
        raise UpdateError("O pacote deve ser baixado por HTTPS.")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, f"m2m_gateway-{version}-py3-none-any.whl")
        h = hashlib.sha256()
        with httpx.stream("GET", url, timeout=120, follow_redirects=True) as r:
            r.raise_for_status()
            with open(path, "wb") as fh:
                for chunk in r.iter_bytes():
                    h.update(chunk)
                    fh.write(chunk)
        if h.hexdigest() != sha256:
            raise UpdateError("SHA-256 do pacote não confere.")
        res = subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "--force-reinstall", path],
                             capture_output=True, text=True, timeout=600)
        if res.returncode != 0:
            raise UpdateError(f"Falha ao instalar: {res.stderr[-400:]}")
    return {"ok": True, "version": version, "restart_required": True}
