#!/usr/bin/env bash
set -euo pipefail

# Encrypted PostgreSQL backup -> Cloudflare R2 (or S3-compatible bucket)
# Required environment variables (typically loaded via .env.prod + restricted key file):
#   POSTGRES_USER, POSTGRES_DB
#   S3_ENDPOINT_URL, S3_ACCESS_KEY_ID, S3_SECRET_ACCESS_KEY, S3_BUCKET_NAME
#   BACKUP_PASSPHRASE_FILE (chmod 0400 file containing symmetric backup passphrase)

COMPOSE_FILE="${COMPOSE_FILE:-compose.prod.yaml}"
BACKUP_PASSPHRASE_FILE="${BACKUP_PASSPHRASE_FILE:-/etc/frameforge/backup.passphrase}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
WORKDIR="$(mktemp -d /tmp/ff-pg-backup-XXXXXX)"
trap 'rm -rf "$WORKDIR"' EXIT

if [[ ! -r "$BACKUP_PASSPHRASE_FILE" ]]; then
  echo "ERROR: readable BACKUP_PASSPHRASE_FILE not found at $BACKUP_PASSPHRASE_FILE" >&2
  exit 1
fi

DUMP_FILE="${WORKDIR}/frameforge-${STAMP}.dump"
ENC_FILE="${DUMP_FILE}.enc"
SHA_FILE="${ENC_FILE}.sha256"

echo "[backup] Dumping PostgreSQL database ${POSTGRES_DB:-frameforge}..."
docker compose -f "$COMPOSE_FILE" exec -T postgres \
  pg_dump -U "${POSTGRES_USER:-frameforge}" -d "${POSTGRES_DB:-frameforge}" -Fc > "$DUMP_FILE"

echo "[backup] Encrypting dump with AES-256-CBC + PBKDF2..."
openssl enc -aes-256-cbc -salt -pbkdf2 -iter 600000 \
  -in "$DUMP_FILE" -out "$ENC_FILE" -pass "file:${BACKUP_PASSPHRASE_FILE}"
rm -f "$DUMP_FILE"

sha256sum "$ENC_FILE" > "$SHA_FILE"

OBJECT_KEY_ENC="backups/postgres/frameforge-${STAMP}.dump.enc"
OBJECT_KEY_SHA="backups/postgres/frameforge-${STAMP}.dump.enc.sha256"

echo "[backup] Uploading encrypted archive to R2 bucket ${S3_BUCKET_NAME}..."
AWS_ACCESS_KEY_ID="${S3_ACCESS_KEY_ID}" \
AWS_SECRET_ACCESS_KEY="${S3_SECRET_ACCESS_KEY}" \
AWS_DEFAULT_REGION="${S3_REGION:-auto}" \
  aws s3 cp "$ENC_FILE" "s3://${S3_BUCKET_NAME}/${OBJECT_KEY_ENC}" --endpoint-url "${S3_ENDPOINT_URL}"

AWS_ACCESS_KEY_ID="${S3_ACCESS_KEY_ID}" \
AWS_SECRET_ACCESS_KEY="${S3_SECRET_ACCESS_KEY}" \
AWS_DEFAULT_REGION="${S3_REGION:-auto}" \
  aws s3 cp "$SHA_FILE" "s3://${S3_BUCKET_NAME}/${OBJECT_KEY_SHA}" --endpoint-url "${S3_ENDPOINT_URL}"

echo "[backup] Completed encrypted backup: s3://${S3_BUCKET_NAME}/${OBJECT_KEY_ENC}"
