"""Armazenamento de objetos: disco local (dev/servidor único) ou S3 compatível (produção).

S3 compatível cobre AWS S3, Cloudflare R2, Backblaze B2, MinIO, DigitalOcean Spaces —
nenhum fornecedor único é exigido.
"""
from __future__ import annotations

import os
from pathlib import Path

from .config import get_settings


class LocalStorage:
    def __init__(self, root: str):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if not str(p).startswith(str(self.root)):
            raise ValueError("chave inválida")
        return p

    def put(self, key: str, data: bytes, content_type: str | None = None) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, p)

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def delete(self, key: str) -> None:
        p = self._path(key)
        if p.exists():
            p.unlink()


class S3Storage:
    def __init__(self):
        import boto3  # dependência opcional

        s = get_settings()
        self.bucket = s.s3_bucket
        self.sse = s.s3_server_side_encryption
        self.client = boto3.client("s3", endpoint_url=s.s3_endpoint_url or None, region_name=s.s3_region or None)

    def put(self, key, data, content_type=None):
        extra = {"ContentType": content_type} if content_type else {}
        if self.sse:
            extra["ServerSideEncryption"] = self.sse
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, **extra)

    def get(self, key):
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def exists(self, key):
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    def delete(self, key):
        self.client.delete_object(Bucket=self.bucket, Key=key)


_storage = None


def storage():
    global _storage
    if _storage is None:
        s = get_settings()
        _storage = S3Storage() if s.storage_backend == "s3" else LocalStorage(s.storage_dir)
    return _storage


def reset_storage():
    global _storage
    _storage = None
