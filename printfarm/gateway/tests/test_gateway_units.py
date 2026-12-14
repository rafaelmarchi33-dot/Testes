import asyncio
import base64
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from m2m_gateway import updater
from m2m_gateway.adapters import UnsupportedAdapter, create_adapter
from m2m_gateway.adapters.bambu import merge, normalize_report
from m2m_gateway.discovery import parse_ssdp
from m2m_gateway.store import LocalConfig, Outbox


def test_outbox_survives_restart_and_acks(tmp_path):
    ob = Outbox(tmp_path / "o.db")
    seqs = [ob.put("telemetry", {"n": i}) for i in range(5)]
    ob.close()
    ob = Outbox(tmp_path / "o.db")  # reinício do serviço: nada se perde
    assert [p["n"] for _, _, p in ob.pending()] == [0, 1, 2, 3, 4]
    ob.ack(seqs[2])
    assert [p["n"] for _, _, p in ob.pending()] == [3, 4]
    assert ob.last_seq() == seqs[-1]


def test_outbox_drops_oldest_telemetry_but_keeps_events(tmp_path):
    ob = Outbox(tmp_path / "o.db", max_rows=3)
    ob.put("event", {"e": 1})
    for i in range(5):
        ob.put("telemetry", {"n": i})
    rows = ob.pending()
    assert len(rows) == 3
    assert rows[0][1] == "event"


def test_local_config_permissions(tmp_path):
    cfg = LocalConfig(tmp_path / "d")
    cfg.set("token", "segredo")
    assert (cfg.path.stat().st_mode & 0o777) == 0o600
    assert LocalConfig(tmp_path / "d").get("token") == "segredo"


def test_bambu_normalize_report_a1():
    st = {}
    merge(st, {"print": {"gcode_state": "RUNNING", "mc_percent": 42, "mc_remaining_time": 30, "nozzle_temper": 219.5,
                         "nozzle_target_temper": 220, "bed_temper": 64.9, "bed_target_temper": 65, "layer_num": 10,
                         "total_layer_num": 100, "subtask_name": "suporte", "print_error": 0,
                         "ams": {"ams": [{"id": "0", "tray": [{"id": "0", "tray_type": "PLA", "tray_color": "FF0000FF", "remain": 80}]}]}}})
    out = normalize_report(st["print"])
    assert out["state"] == "printing" and out["progress"] == 42 and out["remaining_s"] == 1800
    assert out["nozzle_temp"] == 219.5 and out["layer"] == 10
    # delta parcial não apaga campos anteriores
    merge(st, {"print": {"mc_percent": 43}})
    assert normalize_report(st["print"])["nozzle_temp"] == 219.5


def test_ssdp_parse_bambu():
    pkt = (b"NOTIFY * HTTP/1.1\r\nHOST: 239.255.255.250:1990\r\nLocation: 192.168.1.40\r\n"
           b"NT: urn:bambulab-com:device:3dprinter:1\r\nUSN: 03919A000000001\r\nDevModel.bambu.com: N2S\r\n"
           b"DevName.bambu.com: A1 Combo\r\nDevConnect.bambu.com: lan\r\n\r\n")
    d = parse_ssdp(pkt, "192.168.1.40")
    assert d["serial"] == "03919A000000001" and d["model"] == "A1" and d["host"] == "192.168.1.40"


def test_update_signature():
    key = Ed25519PrivateKey.generate()
    pub = key.public_key()
    sig = base64.b64encode(key.sign(b"1.2.3|abc")).decode()
    updater.verify("1.2.3", "abc", sig, pub)
    with pytest.raises(updater.UpdateError):
        updater.verify("1.2.4", "abc", sig, pub)  # assinatura não cobre outra versão


def test_unsupported_brand_declares_nothing():
    a = create_adapter({"id": "x", "adapter": "creality_cloud"})
    assert isinstance(a, UnsupportedAdapter)
    assert not any(c.supported for c in a.capabilities().values())


def test_bambu_requires_serial_and_code():
    from m2m_gateway.adapters.base import AdapterError

    a = create_adapter({"id": "x", "adapter": "bambu_lan", "host": "10.0.0.9", "model": "A1"})
    with pytest.raises(AdapterError):
        asyncio.run(a.connect())


def test_offline_buffer_flushes_when_cloud_returns(tmp_path):
    """Sem nuvem: telemetria vai para o buffer; com a nuvem de volta, é reenviada em ordem e confirmada."""
    import websockets

    from m2m_gateway.agent import Agent

    async def scenario():
        cfg = LocalConfig(tmp_path / "g")
        cfg.data.update({"cloud_url": "http://127.0.0.1:1", "token": "t"})
        agent = Agent(cfg)
        for i in range(3):
            await agent.enqueue("telemetry", {"type": "telemetry", "printer_id": "p", "data": {"i": i}})
        assert agent.outbox.count() == 3
        received = []

        async def handler(ws):
            async for raw in ws:
                msg = json.loads(raw)
                if msg["type"] == "telemetry":
                    received.append(msg["data"]["i"])
                    await ws.send(json.dumps({"type": "ack", "seq": msg["seq"]}))

        async with websockets.serve(handler, "127.0.0.1", 0) as srv:
            port = srv.sockets[0].getsockname()[1]
            agent.cloud_url = f"http://127.0.0.1:{port}"
            task = asyncio.create_task(agent.run())
            for _ in range(50):
                if agent.outbox.count() == 0:
                    break
                await asyncio.sleep(0.1)
            agent.stop()
            await task
        return received, agent

    received, agent = asyncio.run(scenario())
    assert received == [0, 1, 2]


def test_sign_update_tool_matches_gateway_verification(tmp_path):
    import base64
    import importlib.util
    import os

    import pytest
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    from m2m_gateway import updater

    spec = importlib.util.spec_from_file_location("sign_update", os.path.join(os.path.dirname(__file__), "..", "tools", "sign_update.py"))
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    key_path = str(tmp_path / "k.pem")
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        tool.keygen(key_path)
    pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(out.getvalue().strip()))
    wheel = tmp_path / "pkg.whl"
    wheel.write_bytes(b"conteudo")
    offer = tool.sign(key_path, str(wheel), "0.2.0")
    updater.verify(offer["version"], offer["sha256"], offer["signature"], key=pub)
    with pytest.raises(updater.UpdateError):
        updater.verify("0.2.1", offer["sha256"], offer["signature"], key=pub)
