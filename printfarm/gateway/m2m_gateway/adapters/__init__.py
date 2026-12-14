"""Registro de adaptadores por fabricante/protocolo."""
from __future__ import annotations

from .base import AdapterError, Capability, NotSupported, PrinterAdapter, ValidationReport


class UnsupportedAdapter(PrinterAdapter):
    """Equipamentos sem API local documentada: nenhuma capacidade é declarada.

    O sistema exibe a explicação ao usuário em vez de simular conexão.
    """

    adapter_name = "unsupported"
    REASONS = {
        "creality_cloud": "Firmware de fábrica da Creality não oferece API local documentada. Use Klipper/Moonraker ou OctoPrint.",
        "anycubic_lan": "Firmware de fábrica da Anycubic não oferece API local documentada. Use Klipper/Moonraker ou OctoPrint.",
        "elegoo_sdcp": "Adaptador SDCP (Elegoo Centauri) ainda não validado com equipamento real; habilitação pendente.",
    }

    async def connect(self):
        raise NotSupported(self.REASONS.get(self.config.get("adapter"), "Adaptador não suportado."))

    async def disconnect(self):
        return None

    async def get_status(self):
        return self.offline_status(self.REASONS.get(self.config.get("adapter"), "não suportado"))

    def capabilities(self):
        note = self.REASONS.get(self.config.get("adapter"), "não suportado")
        from .base import CAPABILITIES

        return {c: Capability(False, False, note) for c in CAPABILITIES}

    async def validate(self):
        rep = ValidationReport(ok=False)
        rep.add("adaptador", False, self.REASONS.get(self.config.get("adapter"), "não suportado"))
        return rep


# Registro extra (somente testes automatizados injetam adaptadores aqui; produção não usa).
EXTRA_ADAPTERS: dict[str, type] = {}


def create_adapter(config: dict, events=None) -> PrinterAdapter:
    adapter = config.get("adapter")
    if adapter in EXTRA_ADAPTERS:
        return EXTRA_ADAPTERS[adapter](config, events)
    if adapter == "bambu_lan":
        from .bambu import BambuAdapter

        return BambuAdapter(config, events)
    if adapter == "moonraker":
        from .moonraker import MoonrakerAdapter

        return MoonrakerAdapter(config, events)
    if adapter == "octoprint":
        from .octoprint import OctoPrintAdapter

        return OctoPrintAdapter(config, events)
    return UnsupportedAdapter(config, events)


__all__ = ["create_adapter", "PrinterAdapter", "Capability", "ValidationReport", "AdapterError", "NotSupported"]
