#!/usr/bin/env bash
# Restauração a partir de um diretório criado por backup.sh.
# Uso: deploy/restore.sh backups/20260101-031500
# ATENÇÃO: substitui o banco e os arquivos atuais. Pede confirmação digitando RESTAURAR.
set -euo pipefail
cd "$(dirname "$0")/.."
SRC="${1:?informe o diretório do backup}"
[ -f "$SRC/db.dump" ] || { echo "db.dump não encontrado em $SRC"; exit 1; }
(cd "$SRC" && sha256sum -c SHA256SUMS)
set -a; [ -f .env ] && . ./.env; set +a
DC="docker compose"
read -r -p "Isto substituirá os dados atuais. Digite RESTAURAR para continuar: " ok
[ "$ok" = "RESTAURAR" ] || { echo "cancelado"; exit 1; }

$DC stop api web
U="${POSTGRES_USER:-m2m}"; D="${POSTGRES_DB:-m2m}"
$DC exec -T postgres psql -U "$U" -d postgres -c "DROP DATABASE IF EXISTS \"$D\" WITH (FORCE);" -c "CREATE DATABASE \"$D\" OWNER \"$U\";"
$DC exec -T postgres pg_restore -U "$U" -d "$D" --no-owner < "$SRC/db.dump"

if [ -f "$SRC/storage.tar.gz" ]; then
  $DC run --rm --no-deps -T --entrypoint sh api -c "rm -rf /data/storage/* && tar -C /data -xzf -" < "$SRC/storage.tar.gz"
fi
$DC up -d api web
echo "[restore] concluído. Os gateways reconectam sozinhos; confira /api/health."
