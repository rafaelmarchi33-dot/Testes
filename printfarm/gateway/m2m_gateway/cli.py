"""Linha de comando do gateway: m2m-gateway enroll | run | status | discover | test-printer."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import logging.handlers
import signal
import sys

from . import __version__, discovery
from .store import LocalConfig, Outbox, default_dir


def setup_logging(directory, verbose: bool = False):
    level = logging.DEBUG if verbose else logging.INFO
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(level)
    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(fmt)
    root.addHandler(console)
    try:
        logdir = directory / "logs"
        logdir.mkdir(exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(logdir / "gateway.log", maxBytes=5_000_000, backupCount=5)
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        pass
    for noisy in ("websockets", "httpx", "httpcore", "paho"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def cmd_enroll(args, local: LocalConfig):
    from .agent import enroll

    data = enroll(args.cloud, args.code, local)
    print(f"Gateway pareado com sucesso (id {data['gateway_id']}).")
    print(f"Credenciais salvas em {local.path} (permissão 600).")
    print("Inicie o serviço: sudo systemctl enable --now m2m-gateway")


def cmd_run(args, local: LocalConfig):
    from .agent import Agent

    agent = Agent(local)

    async def main():
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, agent.stop)
            except NotImplementedError:  # pragma: no cover
                pass
        await agent.run()

    asyncio.run(main())
    if agent.restart_requested:
        sys.exit(75)  # systemd reinicia (Restart=always) já com a versão nova


def cmd_status(args, local: LocalConfig):
    outbox = Outbox(local.dir / "outbox.db")
    print(json.dumps({
        "version": __version__, "dir": str(local.dir), "cloud_url": local.get("cloud_url"),
        "gateway_id": local.get("gateway_id"), "paired": bool(local.get("token")),
        "buffered_messages": outbox.count(), "pinned_printers": len(local.get("fingerprints", {})),
    }, indent=2, ensure_ascii=False))


def cmd_pins(args, local: LocalConfig):
    """Lista ou remove certificados fixados (TOFU). Pare o serviço antes de remover."""
    pins = dict(local.get("fingerprints", {}))
    if args.forget:
        if args.forget not in pins:
            print(f"Nenhum certificado fixado para {args.forget}.")
            sys.exit(1)
        del pins[args.forget]
        local.set("fingerprints", pins)
        print(f"Certificado de {args.forget} removido; será fixado de novo na próxima conexão. "
              "Confirme antes que a impressora é a mesma (troca de placa/reset).")
        return
    print(json.dumps(pins, indent=2))


def cmd_discover(args, local: LocalConfig):
    devices = asyncio.run(discovery.discover(args.timeout, http_probe=not args.no_http))
    if not devices:
        print("Nenhuma impressora encontrada. Bambu Lab: confirme que está na mesma rede/VLAN que o gateway.")
    for d in devices:
        print(json.dumps(d, ensure_ascii=False))


def cmd_test_printer(args, local: LocalConfig):
    """Testa uma impressora localmente, sem nuvem (útil na instalação)."""
    from .adapters import create_adapter

    creds = {}
    if args.access_code:
        creds["access_code"] = args.access_code
    if args.api_key:
        creds["api_key"] = args.api_key
    cfg = {"id": "teste-local", "adapter": args.adapter, "host": args.host, "port": args.port,
           "serial": args.serial, "model": args.model, "credentials": creds, "options": {}}

    async def run():
        adapter = create_adapter(cfg, lambda pid, k, m, d: print(f"[{k}] {m}"))
        report = await adapter.validate()
        print(json.dumps(report.as_dict(), indent=2, ensure_ascii=False))
        try:
            await adapter.disconnect()
        except Exception:
            pass

    asyncio.run(run())


def main(argv=None):
    ap = argparse.ArgumentParser(prog="m2m-gateway", description="M2M Edge Gateway")
    ap.add_argument("--dir", help="diretório de dados (padrão /var/lib/m2m-gateway)")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("enroll", help="parear com a nuvem usando o código exibido no painel")
    p.add_argument("--cloud", required=True, help="URL da API, ex.: https://api.suaempresa.com.br")
    p.add_argument("--code", required=True)
    sub.add_parser("run", help="executar o serviço")
    sub.add_parser("status", help="estado local")
    p = sub.add_parser("discover", help="procurar impressoras na rede local")
    p.add_argument("--timeout", type=float, default=8)
    p.add_argument("--no-http", action="store_true")
    p = sub.add_parser("pins", help="listar/remover certificados TLS fixados das impressoras")
    p.add_argument("--forget", metavar="PRINTER_ID", help="remove o certificado fixado desta impressora")
    p = sub.add_parser("test-printer", help="validar a conexão com uma impressora sem a nuvem")
    p.add_argument("--adapter", required=True, choices=["bambu_lan", "moonraker", "octoprint"])
    p.add_argument("--host", required=True)
    p.add_argument("--port", type=int)
    p.add_argument("--serial")
    p.add_argument("--model")
    p.add_argument("--access-code")
    p.add_argument("--api-key")
    args = ap.parse_args(argv)

    from pathlib import Path

    directory = Path(args.dir) if args.dir else default_dir()
    local = LocalConfig(directory)
    setup_logging(directory, args.verbose)
    {"enroll": cmd_enroll, "run": cmd_run, "status": cmd_status, "discover": cmd_discover, "pins": cmd_pins,
     "test-printer": cmd_test_printer}[args.cmd](args, local)


if __name__ == "__main__":
    main()
