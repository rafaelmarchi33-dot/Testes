"""Catálogo de modelos conhecidos: adaptador recomendado, volume, recursos e capacidades esperadas.

As capacidades aqui são EXPECTATIVAS por adaptador. As capacidades efetivas de cada máquina
são confirmadas pelo gateway (``capabilities`` no handshake/validação) e gravadas em
``printer_capabilities``.
"""
from __future__ import annotations

ALL_CAPABILITIES = [
    "status", "telemetry", "temperature", "job_progress", "camera", "upload_file",
    "start_print", "pause_print", "resume_print", "cancel_print", "ams", "light",
]

CAPABILITY_PT = {
    "status": "Status", "telemetry": "Telemetria", "temperature": "Temperaturas", "job_progress": "Progresso",
    "camera": "Câmera", "upload_file": "Envio de arquivo", "start_print": "Iniciar", "pause_print": "Pausar",
    "resume_print": "Retomar", "cancel_print": "Cancelar", "ams": "AMS / multimaterial", "light": "Luz",
}

ADAPTERS = {
    "bambu_lan": {
        "label": "Bambu Lab (LAN — MQTT/FTPS)",
        "credentials": ["access_code"],
        "requires_serial": True,
        "notes": "Requer LAN Only Mode e Developer Mode ativos na impressora para controle por terceiros "
                 "(firmware com Authorization Control). Sem Developer Mode a máquina pode recusar comandos.",
        "expected": {c: True for c in ["status", "telemetry", "temperature", "job_progress", "camera", "upload_file",
                                       "start_print", "pause_print", "resume_print", "cancel_print", "ams", "light"]},
    },
    "moonraker": {
        "label": "Klipper / Moonraker (HTTP)",
        "credentials": ["api_key (opcional)"],
        "requires_serial": False,
        "notes": "Creality K1/K2 com root, Elegoo Neptune 4, Anycubic Kobra com Klipper e máquinas Voron usam Moonraker.",
        "expected": {c: True for c in ["status", "telemetry", "temperature", "job_progress", "camera", "upload_file",
                                       "start_print", "pause_print", "resume_print", "cancel_print"]},
    },
    "octoprint": {
        "label": "OctoPrint (HTTP)",
        "credentials": ["api_key"],
        "requires_serial": False,
        "notes": "Qualquer impressora Marlin conectada a um OctoPrint (Ender, Anycubic, Elegoo...).",
        "expected": {c: True for c in ["status", "telemetry", "temperature", "job_progress", "camera", "upload_file",
                                       "start_print", "pause_print", "resume_print", "cancel_print"]},
    },
    "creality_cloud": {
        "label": "Creality (firmware de fábrica) — não suportado sem Klipper/OctoPrint",
        "credentials": [],
        "requires_serial": False,
        "notes": "O firmware de fábrica não expõe API local documentada para controle. Use Moonraker (root) ou OctoPrint.",
        "expected": {},
    },
    "elegoo_sdcp": {
        "label": "Elegoo SDCP (Centauri Carbon) — em preparação",
        "credentials": [],
        "requires_serial": False,
        "notes": "Protocolo SDCP via WebSocket local. Adaptador estruturado; habilitar após validação com equipamento real.",
        "expected": {},
    },
    "anycubic_lan": {
        "label": "Anycubic (firmware de fábrica) — não suportado sem Klipper/OctoPrint",
        "credentials": [],
        "requires_serial": False,
        "notes": "Sem API local documentada pelo fabricante. Use Kobra com Klipper (Moonraker) ou OctoPrint.",
        "expected": {},
    },
}

# Modelos: nome canônico -> dados
MODELS = {
    "A1": {"brand": "Bambu Lab", "adapter": "bambu_lan", "build_volume": {"x": 256, "y": 256, "z": 256},
           "features": ["camera", "ams_lite"], "power_watts": 95, "codes": ["N2S"]},
    "A1 mini": {"brand": "Bambu Lab", "adapter": "bambu_lan", "build_volume": {"x": 180, "y": 180, "z": 180},
                "features": ["camera", "ams_lite"], "power_watts": 80, "codes": ["N1"]},
    "P1P": {"brand": "Bambu Lab", "adapter": "bambu_lan", "build_volume": {"x": 256, "y": 256, "z": 256},
            "features": ["ams"], "power_watts": 110, "codes": ["C11"]},
    "P1S": {"brand": "Bambu Lab", "adapter": "bambu_lan", "build_volume": {"x": 256, "y": 256, "z": 256},
            "features": ["camera", "ams", "enclosure"], "power_watts": 120, "codes": ["C12"]},
    "X1 Carbon": {"brand": "Bambu Lab", "adapter": "bambu_lan", "build_volume": {"x": 256, "y": 256, "z": 256},
                  "features": ["camera", "ams", "enclosure", "lidar"], "power_watts": 130, "codes": ["BL-P001", "3DPrinter-X1-Carbon"]},
    "X1E": {"brand": "Bambu Lab", "adapter": "bambu_lan", "build_volume": {"x": 256, "y": 256, "z": 256},
            "features": ["camera", "ams", "enclosure", "lidar"], "power_watts": 140, "codes": ["C13"]},
    "K1": {"brand": "Creality", "adapter": "moonraker", "build_volume": {"x": 220, "y": 220, "z": 250},
           "features": ["camera", "enclosure"], "power_watts": 120, "codes": []},
    "K1 Max": {"brand": "Creality", "adapter": "moonraker", "build_volume": {"x": 300, "y": 300, "z": 300},
               "features": ["camera", "enclosure"], "power_watts": 150, "codes": []},
    "Ender-3 V3": {"brand": "Creality", "adapter": "octoprint", "build_volume": {"x": 220, "y": 220, "z": 250},
                   "features": [], "power_watts": 110, "codes": []},
    "Kobra 3": {"brand": "Anycubic", "adapter": "octoprint", "build_volume": {"x": 250, "y": 250, "z": 260},
                "features": [], "power_watts": 120, "codes": []},
    "Neptune 4 Pro": {"brand": "Elegoo", "adapter": "moonraker", "build_volume": {"x": 225, "y": 225, "z": 265},
                      "features": [], "power_watts": 120, "codes": []},
    "Centauri Carbon": {"brand": "Elegoo", "adapter": "elegoo_sdcp", "build_volume": {"x": 256, "y": 256, "z": 256},
                        "features": ["camera", "enclosure"], "power_watts": 130, "codes": []},
    "Voron 2.4": {"brand": "Voron", "adapter": "moonraker", "build_volume": {"x": 300, "y": 300, "z": 280},
                  "features": ["enclosure"], "power_watts": 200, "codes": []},
}

_ALIASES = {
    "bambu lab a1": "A1", "a1": "A1", "bambu lab a1 mini": "A1 mini", "a1 mini": "A1 mini", "a1mini": "A1 mini",
    "bambu lab p1s": "P1S", "p1s": "P1S", "bambu lab p1p": "P1P", "p1p": "P1P",
    "bambu lab x1 carbon": "X1 Carbon", "x1 carbon": "X1 Carbon", "x1c": "X1 Carbon", "bambu lab x1e": "X1E",
}


def canonical_model(name: str | None) -> str | None:
    """Converte nomes/códigos vindos de slicers e firmwares em nome canônico."""
    if not name:
        return None
    n = name.strip()
    for model, data in MODELS.items():
        if n in data.get("codes", []):
            return model
    low = n.lower().replace("  ", " ")
    if low in _ALIASES:
        return _ALIASES[low]
    for model in MODELS:
        if low == model.lower():
            return model
    return n
