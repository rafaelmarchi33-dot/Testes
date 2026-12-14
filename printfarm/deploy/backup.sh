#!/usr/bin/env bash
# Backup completo: banco PostgreSQL (pg_dump formato custom) + arquivos enviados (volume de storage).
# Uso: deploy/backup.sh [diretório-destino]   (padrão: ./backups)
# Agende diariamente, ex. no cron do host:  15 3 * * *  cd /opt/m2m-printfarm && deploy/backup.sh /srv/backups
# Retenção: BACKUP_KEEP_DAYS (padrão 14). Copie o diretório para fora do servidor (S3, outro host).
set -euo pipefail
cd "$(dirname "$0")/.."
DEST="${1:-./backups}"
KEEP="${BACKUP_KEEP_DAYS:-14}"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="$DEST/$STAMP"
mkdir -p "$OUT"
set -a; [ -f .env ] && . ./.env; set +a
DC="docker compose"

echo "[backup] banco de dados → $OUT/db.dump"
$DC exec -T postgres pg_dump -U "${POSTGRES_USER:-m2m}" -d "${POSTGRES_DB:-m2m}" -Fc --no-owner > "$OUT/db.dump"

if [ "${STORAGE_BACKEND:-local}" = "local" ]; then
  echo "[backup] arquivos → $OUT/storage.tar.gz"
  $DC exec -T api tar -C /data -czf - storage > "$OUT/storage.tar.gz"
else
  echo "[backup] STORAGE_BACKEND=${STORAGE_BACKEND}: arquivos ficam no bucket; ative versionamento/replicação no provedor."
fi

(cd "$OUT" && sha256sum ./* > SHA256SUMS)
echo "[backup] verificando o dump"
$DC exec -T postgres pg_restore --list < "$OUT/db.dump" > /dev/null
find "$DEST" -mindepth 1 -maxdepth 1 -type d -mtime +"$KEEP" -exec rm -rf {} +
echo "[backup] concluído: $OUT"
