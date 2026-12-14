from conftest import STRONG, auth_headers

from app.models import Gateway, Organization, Printer, Role, User
from app.security import decrypt_json, encrypt_json, hash_password, password_problems


def test_setup_only_once_and_weak_password(client):
    assert client.get("/api/auth/status").json()["needs_setup"] is True
    weak = client.post("/api/auth/setup", json={"organization": "X", "name": "A", "email": "a@b.com", "password": "123"})
    assert weak.status_code == 422
    ok = client.post("/api/auth/setup", json={"organization": "X", "name": "A", "email": "a@b.com", "password": STRONG})
    assert ok.status_code == 200
    again = client.post("/api/auth/setup", json={"organization": "Y", "name": "B", "email": "b@b.com", "password": STRONG})
    assert again.status_code == 409


def test_login_lockout_and_refresh_rotation(client, admin):
    client.headers.pop("Authorization")
    for _ in range(5):
        assert client.post("/api/auth/login", json={"email": "admin@teste.com", "password": "errada"}).status_code == 401
    # conta bloqueada mesmo com a senha certa
    assert client.post("/api/auth/login", json={"email": "admin@teste.com", "password": STRONG}).status_code == 423
    from app.db import SessionLocal
    from app.models import AuditLog
    with SessionLocal() as db:
        actions = [a.action for a in db.query(AuditLog).all()]
    assert actions.count("auth.login_failed") == 5 and "auth.locked" in actions

    refresh = admin["refresh_token"]
    r = client.post("/api/auth/refresh", json={"refresh_token": refresh})
    assert r.status_code == 200
    # token de atualização é de uso único (rotação)
    assert client.post("/api/auth/refresh", json={"refresh_token": refresh}).status_code == 401


def test_requires_authentication(client):
    assert client.get("/api/printers").status_code == 401
    assert client.get("/api/printers", headers=auth_headers("token-invalido")).status_code == 401


def test_rbac_viewer_cannot_manage(client, admin):
    r = client.post("/api/users", json={"name": "Consulta", "email": "ver@teste.com", "password": STRONG, "role": "viewer"})
    assert r.status_code == 200, r.text
    tok = client.post("/api/auth/login", json={"email": "ver@teste.com", "password": STRONG}).json()["access_token"]
    h = auth_headers(tok)
    assert client.get("/api/printers", headers=h).status_code == 200
    assert client.post("/api/gateways", json={"name": "GW"}, headers=h).status_code == 403
    assert client.get("/api/users", headers=h).status_code == 403
    assert client.get("/api/finance/summary", headers=h).status_code == 403


def test_multi_tenant_isolation(client, admin, db):
    other = Organization(name="Outra")
    db.add(other)
    db.flush()
    gw = Gateway(organization_id=other.id, name="gw-alheio", status="offline")
    db.add(gw)
    db.flush()
    p = Printer(organization_id=other.id, name="Alheia", brand="Bambu Lab", model="A1", adapter="bambu_lan", gateway_id=gw.id)
    db.add(p)
    role = db.query(Role).filter_by(key="admin").one()
    db.add(User(organization_id=other.id, role_id=role.id, email="x@outra.com", name="X", password_hash=hash_password(STRONG)))
    db.commit()
    assert client.get(f"/api/printers/{p.id}").status_code == 404
    assert all(x["id"] != p.id for x in client.get("/api/printers").json())
    # não pode cadastrar impressora em gateway de outra organização
    r = client.post("/api/printers", json={"name": "P", "brand": "Voron", "model": "Voron 2.4", "adapter": "moonraker",
                                           "gateway_id": gw.id, "host": "10.0.0.2"})
    assert r.status_code in (403, 404, 422)


def test_credentials_encrypted_at_rest(client, admin, db):
    r = client.post("/api/printers", json={"name": "A1 Combo", "brand": "Bambu Lab", "model": "A1", "adapter": "bambu_lan",
                                           "serial": "03919A000000001", "host": "192.168.0.50",
                                           "credentials": {"access_code": "12345678"}})
    assert r.status_code == 200, r.text
    body = r.text
    assert "12345678" not in body  # nunca devolvido pela API
    p = db.get(Printer, r.json()["id"])
    assert "12345678" not in (p.credentials_enc or "")
    assert decrypt_json(p.credentials_enc) == {"access_code": "12345678"}
    # capacidades começam não confirmadas e impressora não aparece como online
    assert p.connection != "online"
    assert not any(c.supported for c in p.capabilities)


def test_crypto_and_password_rules():
    tok = encrypt_json({"a": 1})
    assert tok.startswith("v1:") and decrypt_json(tok) == {"a": 1}
    assert encrypt_json({"a": 1}) != tok  # nonce aleatório
    assert password_problems("curta")
    assert not password_problems(STRONG)
