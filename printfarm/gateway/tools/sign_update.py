#!/usr/bin/env python3
"""Assinatura de pacotes de atualização do M2M Edge Gateway (Ed25519).

  python tools/sign_update.py keygen chave_privada.pem
      Gera o par de chaves e imprime a chave PÚBLICA (base64), que vai para
      /etc/m2m-gateway/update_public_key em cada gateway. Guarde a privada FORA do servidor cloud.

  python tools/sign_update.py sign chave_privada.pem dist/m2m_gateway-0.2.0-py3-none-any.whl 0.2.0
      Imprime o JSON {version, sha256, signature}. Acrescente "url" (HTTPS onde o .whl foi publicado)
      e envie para POST /api/gateways/{id}/update.
"""
import base64
import hashlib
import json
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def keygen(path: str) -> None:
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    with open(path, "xb") as fh:
        fh.write(pem)
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    print(base64.b64encode(pub).decode())


def sign(key_path: str, wheel: str, version: str) -> dict:
    with open(key_path, "rb") as fh:
        key = serialization.load_pem_private_key(fh.read(), password=None)
    digest = hashlib.sha256(open(wheel, "rb").read()).hexdigest()
    sig = key.sign(f"{version}|{digest}".encode())
    return {"version": version, "sha256": digest, "signature": base64.b64encode(sig).decode()}


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "keygen":
        keygen(sys.argv[2])
    elif len(sys.argv) == 5 and sys.argv[1] == "sign":
        print(json.dumps(sign(sys.argv[2], sys.argv[3], sys.argv[4]), indent=2))
    else:
        print(__doc__)
        sys.exit(2)
