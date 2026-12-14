#!/usr/bin/env bash
# Instalação do M2M Edge Gateway em Raspberry Pi OS (64-bit) / Debian / Ubuntu.
# Uso: sudo ./install.sh [--cloud https://api.exemplo.com --code ABCD-EFGH]
set -euo pipefail

SRC_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PREFIX=/opt/m2m-gateway
DATA=/var/lib/m2m-gateway
CLOUD=""; CODE=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --cloud) CLOUD="$2"; shift 2;;
    --code) CODE="$2"; shift 2;;
    *) echo "Opção desconhecida: $1"; exit 1;;
  esac
done

if [[ $EUID -ne 0 ]]; then echo "Execute com sudo."; exit 1; fi

echo "==> Dependências do sistema"
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip ffmpeg ca-certificates

echo "==> Usuário de serviço"
id m2m-gateway >/dev/null 2>&1 || useradd --system --home "$DATA" --shell /usr/sbin/nologin m2m-gateway
install -d -o m2m-gateway -g m2m-gateway -m 700 "$DATA"
install -d -m 755 /etc/m2m-gateway

echo "==> Ambiente Python"
python3 -m venv "$PREFIX/venv"
"$PREFIX/venv/bin/pip" install -q --upgrade pip
"$PREFIX/venv/bin/pip" install -q "$SRC_DIR"
chown -R m2m-gateway:m2m-gateway "$PREFIX"

ln -sf "$PREFIX/venv/bin/m2m-gateway" /usr/local/bin/m2m-gateway
install -m 644 "$SRC_DIR/deploy/m2m-gateway.service" /etc/systemd/system/m2m-gateway.service
systemctl daemon-reload

if [[ -n "$CLOUD" && -n "$CODE" ]]; then
  echo "==> Pareamento"
  sudo -u m2m-gateway M2M_GATEWAY_DIR="$DATA" "$PREFIX/venv/bin/m2m-gateway" enroll --cloud "$CLOUD" --code "$CODE"
  systemctl enable --now m2m-gateway
  echo "Serviço iniciado. Logs: journalctl -u m2m-gateway -f"
else
  echo "Instalado. Pareie com:"
  echo "  sudo -u m2m-gateway M2M_GATEWAY_DIR=$DATA m2m-gateway enroll --cloud <URL> --code <CÓDIGO>"
  echo "  sudo systemctl enable --now m2m-gateway"
fi
