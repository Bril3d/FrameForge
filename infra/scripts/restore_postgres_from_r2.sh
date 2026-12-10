#!/usr/bin/env bash
set -euo pipefail

# Encrypted PostgreSQL restore drill from Cloudflare R2
# Usage:
#   TARGET_DB=frameforge_restore_drill ./infra/scripts/restore_postgres_from_r2.sh frameforge-20261210T120000Z.dump.enc

ARCHIVE_NAME="${1:?Usage: restore_postgres_from_r2.sh <archive-filename.dump.enc>}"
COMPOSE_FILE="${COMPOSE_FILE:-compose.prod.yaml}"
BACKUP_PASSPHRASE_FILE="${BACKUP_PASSPHRASE_FILE:-/etc/frameforge/backup.passphrase}"
TARGET_DB="${TARGET_DB:-frameforge_restore_drill}"

WORKDIR="$(mktemp -d /tmp/ff-pg-restore-XXXXXX)"
trap 'rm -rf "$WORKDIR"' EXIT

ENC_FILE="${WORKDIR}/${ARCHIVE_NAME}"
SHA_FILE="${ENC_FILE}.sha256"
DEC_FILE="${WORKDIR}/restored.dump"

AWS_ACCESS_KEY_ID="${S3_ACCESS_KEY_ID}" \
AWS_SECRET_ACCESS_KEY="${S3_SECRET_ACCESS_KEY}" \
AWS_DEFAULT_REGION="${S3_REGION:-auto}" \
  aws s3 cp "s3://${S3_BUCKET_NAME}/backups/postgres/${ARCHIVE_NAME}" "$ENC_FILE" --endpoint-url "${S3_ENDPOINT_URL}"

AWS_ACCESS_KEY_ID="${S3_ACCESS_KEY_ID}" \
AWS_SECRET_ACCESS_KEY="${S3_SECRET_ACCESS_KEY}" \
AWS_DEFAULT_REGION="${S3_REGION:-auto}" \
  aws s3 cp "s3://${S3_BUCKET_NAME}/backups/postgres/${ARCHIVE_NAME}.sha256" "$SHA_FILE" --endpoint-url "${S3_ENDPOINT_URL}"

echo "[restore] Verifying SHA-256 digest..."
EXPECTED_HASH="$(awk '{print $1}' "$SHA_FILE")"
ACTUAL_HASH="$(sha256sum "$ENC_FILE" | awk '{print $1}')"
if [[ "$EXPECTED_HASH" != "$ACTUAL_HASH" ]]; then
  echo "ERROR: Checksum mismatch (expected $EXPECTED_HASH, got $ACTUAL_HASH)" >&2
  exit 1
fi

echo "[restore] Decrypting archive..."
openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 \
  -in "$ENC_FILE" -out "$DEC_FILE" -pass "file:${BACKUP_PASSPHRASE_FILE}"

echo "[restore] Preparing clean target database ${TARGET_DB}..."
docker compose -f "$COMPOSE_FILE" exec -T postgres \
  psql -U "${POSTGRES_USER:-frameforge}" -d postgres \
  -c "DROP DATABASE IF EXISTS \"${TARGET_DB}\";" \
  -c "CREATE DATABASE \"${TARGET_DB}\" OWNER \"${POSTGRES_USER:-frameforge}\";"

echo "[restore] Running pg_restore into ${TARGET_DB}..."
cat "$DEC_FILE" | docker compose -f "$COMPOSE_FILE" exec -T postgres \
  pg_restore -U "${POSTGRES_USER:-frameforge}" -d "${TARGET_DB}" --no-owner --single-transaction

echo "[restore] Sanity-checking restored tables..."
docker compose -f "$COMPOSE_FILE" exec -T postgres \
  psql -U "${POSTGRES_USER:-frameforge}" -d "${TARGET_DB}" \
  -c "SELECT count(*) AS users_count FROM users;" \
  -c "SELECT count(*) AS projects_count FROM projects;"

echo "[restore] Drill completed successfully against ${TARGET_DB}."

