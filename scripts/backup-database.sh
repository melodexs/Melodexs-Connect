#!/usr/bin/env bash
# Encrypted logical backup of the production database, with self-verification.
#
# Needs: BACKUP_DATABASE_URL, BACKUP_PASSPHRASE; pg_dump, pg_restore, gpg.
# Output: backup-out/melodex-<UTC timestamp>.dump.gpg
#
# Excluded on purpose: `sessions` (login tokens: restoring them could sign
# people back in) and `api_rate_limits` (temporary counters).
set -euo pipefail

: "${BACKUP_DATABASE_URL:?BACKUP_DATABASE_URL is required}"
: "${BACKUP_PASSPHRASE:?BACKUP_PASSPHRASE is required}"

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
out="backup-out"
mkdir -p "$out"
dump="$out/melodex-$stamp.dump"
enc="$dump.gpg"

# Never leave plaintext customer data behind, whether the run succeeds or fails.
cleanup() { shred -u "$dump" 2>/dev/null || rm -f "$dump"; }
trap cleanup EXIT

# Custom format: compressed, and pg_restore can list or selectively restore it.
pg_dump --format=custom --no-owner --no-privileges \
  --exclude-table-data=public.sessions \
  --exclude-table-data=public.api_rate_limits \
  --dbname="$BACKUP_DATABASE_URL" --file="$dump"

# 1) The dump must be a readable archive that contains the tables we care about.
listing="$(pg_restore --list "$dump")"
for table in users transactions data_plans providers; do
  grep -q "TABLE public $table " <<<"$listing" || { echo "::error::backup is missing table $table"; exit 1; }
done

# 2) The data must actually be in it, not just the structure.
rows="$(pg_restore --data-only --table=users -f - "$dump" | grep -c '^[0-9]' || true)"
test "$rows" -ge 1 || { echo "::error::users table has no rows in the backup"; exit 1; }

# 3) Encrypt (AES-256) and delete the plaintext immediately.
printf '%s' "$BACKUP_PASSPHRASE" | gpg --batch --yes --pinentry-mode loopback \
  --passphrase-fd 0 --symmetric --cipher-algo AES256 --output "$enc" "$dump"
cleanup

# 4) Prove the encrypted file opens with the passphrase and is still a valid archive.
printf '%s' "$BACKUP_PASSPHRASE" | gpg --batch --pinentry-mode loopback --passphrase-fd 0 -d "$enc" \
  | pg_restore --list >/dev/null \
  || { echo "::error::encrypted backup failed its decrypt-and-read check"; exit 1; }

trap - EXIT
cleanup
size="$(du -h "$enc" | cut -f1)"
echo "Backup OK: $enc ($size), users rows: $rows"
