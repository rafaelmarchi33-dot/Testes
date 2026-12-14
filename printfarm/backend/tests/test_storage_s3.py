"""Armazenamento S3 compatível, testado contra um S3 em memória (moto) — sem credenciais reais."""
import pytest

moto = pytest.importorskip("moto")


def test_s3_storage_roundtrip(monkeypatch):
    import boto3
    from app import storage as st
    from app.config import get_settings

    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    s = get_settings()
    monkeypatch.setattr(s, "s3_bucket", "m2m-test")
    monkeypatch.setattr(s, "s3_region", "us-east-1")
    monkeypatch.setattr(s, "s3_endpoint_url", None)
    with moto.mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="m2m-test")
        store = st.S3Storage()
        store.put("files/a.gcode", b"G28\n", "text/plain")
        assert store.exists("files/a.gcode")
        assert store.get("files/a.gcode") == b"G28\n"
        head = store.client.head_object(Bucket="m2m-test", Key="files/a.gcode")
        assert head["ServerSideEncryption"] == "AES256"
        store.delete("files/a.gcode")
        assert not store.exists("files/a.gcode")
