"""Descoberta de impressoras na rede local.

- Bambu Lab: as impressoras anunciam-se por SSDP (UDP 1990/2021) com número de série,
  modelo e nome — apenas escutamos os anúncios.
- Moonraker (porta 7125) e OctoPrint (/api/version): sondagem HTTP opcional na sub-rede /24.
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
import struct
import time

import httpx

BAMBU_CODES = {"N2S": "A1", "N1": "A1 mini", "C11": "P1P", "C12": "P1S", "BL-P001": "X1 Carbon",
               "3DPrinter-X1-Carbon": "X1 Carbon", "C13": "X1E", "BL-P002": "X1"}


def parse_ssdp(data: bytes, addr: str) -> dict | None:
    text = data.decode("utf-8", "ignore")
    if "bambu" not in text.lower():
        return None
    headers = {}
    for line in text.split("\r\n")[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    code = headers.get("devmodel.bambu.com")
    return {"brand": "Bambu Lab", "adapter": "bambu_lan", "host": headers.get("location") or addr,
            "serial": headers.get("usn"), "name": headers.get("devname.bambu.com"),
            "model": BAMBU_CODES.get(code or "", code), "model_code": code,
            "connect_mode": headers.get("devconnect.bambu.com"), "bind": headers.get("devbind.bambu.com"),
            "firmware": headers.get("devversion.bambu.com")}


def local_ip() -> str | None:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


async def listen_bambu(timeout: float = 8.0) -> list[dict]:
    found: dict[str, dict] = {}

    def _listen(port: int):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("", port))
            mreq = struct.pack("4sl", socket.inet_aton("239.255.255.250"), socket.INADDR_ANY)
            try:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            except OSError:
                pass
            sock.settimeout(0.5)
            end = time.time() + timeout
            while time.time() < end:
                try:
                    data, (addr, _) = sock.recvfrom(4096)
                except socket.timeout:
                    continue
                dev = parse_ssdp(data, addr)
                if dev and dev.get("serial"):
                    found[dev["serial"]] = dev
        except OSError:
            pass
        finally:
            sock.close()

    await asyncio.gather(asyncio.to_thread(_listen, 2021), asyncio.to_thread(_listen, 1990))
    return list(found.values())


async def probe_http(subnet_ip: str | None = None, concurrency: int = 64) -> list[dict]:
    ip = subnet_ip or local_ip()
    if not ip:
        return []
    net = ipaddress.ip_network(f"{ip}/24", strict=False)
    sem = asyncio.Semaphore(concurrency)
    out: list[dict] = []

    async def check(host: str):
        async with sem:
            async with httpx.AsyncClient(timeout=1.5) as c:
                try:
                    r = await c.get(f"http://{host}:7125/server/info")
                    if r.status_code == 200 and "klippy_state" in r.text:
                        out.append({"brand": "Klipper", "adapter": "moonraker", "host": host, "port": 7125,
                                    "name": f"Moonraker {host}"})
                        return
                except httpx.HTTPError:
                    pass
                try:
                    r = await c.get(f"http://{host}/api/version")
                    if r.status_code in (200, 401, 403) and "octoprint" in r.text.lower() + str(r.headers).lower():
                        out.append({"brand": "OctoPrint", "adapter": "octoprint", "host": host, "port": 80,
                                    "name": f"OctoPrint {host}"})
                except httpx.HTTPError:
                    pass

    await asyncio.gather(*(check(str(h)) for h in net.hosts() if str(h) != ip))
    return out


async def discover(timeout: float = 8.0, http_probe: bool = True) -> list[dict]:
    tasks = [listen_bambu(timeout)]
    if http_probe:
        tasks.append(probe_http())
    results = await asyncio.gather(*tasks, return_exceptions=True)
    devices: list[dict] = []
    for r in results:
        if isinstance(r, list):
            devices.extend(r)
    return devices
