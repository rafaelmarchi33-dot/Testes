from app.models import AIAlert, Camera, Printer, PrintJob
from app.services import scheduler, vision

from test_production_flow import _setup


def test_vision_requires_two_confident_frames_and_never_pauses(client, admin, db):
    _, _, _, pr = _setup(client)
    printer = db.get(Printer, pr["id"])
    cam = Camera(organization_id=printer.organization_id, printer_id=printer.id, name="cam", kind="snapshot_url")
    db.add(cam)
    db.commit()
    jpeg = b"\xff\xd8fake\xff\xd9"
    weak = {"available": True, "issue": "spaghetti", "confidence": 0.5}
    strong = {"available": True, "issue": "spaghetti", "confidence": 0.92, "recommendation": "Verifique a peça."}
    assert vision.register_analysis(db, cam, printer, weak, jpeg) is None
    assert vision.register_analysis(db, cam, printer, strong, jpeg) is None  # 1º quadro: só aguarda confirmação
    alert_id = vision.register_analysis(db, cam, printer, strong, jpeg)
    db.commit()
    assert alert_id
    a = db.get(AIAlert, alert_id)
    assert "NÃO foi pausada" in a.recommendation
    assert a.evidence["consecutive_frames"] == 2
    # nenhum comando foi enviado à impressora
    assert client.get(f"/api/printers/{printer.id}/commands").json() == []


def test_scheduler_blocks_incompatible_format_and_offline(client, admin, db):
    f, _, _, pr = _setup(client)
    jobs = client.post("/api/jobs", json={"file_id": f["id"], "material": "PLA", "color": "Preto"}).json()
    job = db.get(PrintJob, (jobs[0] if isinstance(jobs, list) else jobs["jobs"][0])["id"])
    voron = db.get(Printer, pr["id"])
    ok, reasons, _ = scheduler.check_compat(db, job, voron)
    assert not ok and any("offline" in r.lower() or "conect" in r.lower() or "dispon" in r.lower() for r in reasons)
    bambu = client.post("/api/printers", json={"name": "A1", "brand": "Bambu Lab", "model": "A1", "adapter": "bambu_lan",
                                               "serial": "SERIAL1", "host": "10.0.0.6"}).json()
    b = db.get(Printer, bambu["id"])
    b.connection, b.status = "online", "idle"
    db.commit()
    ok, reasons, _ = scheduler.check_compat(db, job, b)
    assert not ok, "G-code Klipper não pode ser enviado a uma Bambu Lab"
    # distribuição automática não atribui nada incompatível
    assert all(x.get("printer_id") != b.id for x in scheduler.assign_queue(db, b.organization_id, dry_run=True))
