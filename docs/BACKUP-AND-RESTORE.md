# Database backup and restore

## Why this exists

Production runs on Neon PostgreSQL. The project keeps **6 hours** of point-in-time
history (`history_retention_seconds = 21600`). A mistake noticed the next morning
is beyond Neon's own restore window, so a nightly backup covers the gap.

## What runs

`.github/workflows/database-backup.yml` runs every night at **01:30 UTC (02:30
Lagos)** and on demand (Actions tab > Database backup > Run workflow).

It runs `scripts/backup-database.sh`, which:

1. dumps the database with `pg_dump` (custom format, compressed);
2. checks the dump lists `users`, `transactions`, `data_plans`, `providers` and that
   `users` really contains rows;
3. encrypts it with **AES-256** using `BACKUP_PASSPHRASE` and deletes the plaintext;
4. decrypts it again and reads it, proving the encrypted file is usable;
5. uploads the encrypted file as an Actions artifact kept for **90 days**.

Any failed check turns the run red, and GitHub emails the repository owner. The
plaintext is removed on success *and* on failure.

**Left out on purpose:** the *contents* of `sessions` (login tokens, so a restore
cannot sign people back in) and `api_rate_limits` (temporary counters). Their
structure is still restored.

## What a backup contains

Every customer's name, email, phone number, password hash, purchase PIN hash and
wallet balance, plus every transaction. Treat it like the live database:

* it is encrypted before it leaves the runner;
* the passphrase is held by the owner only. **Without it a backup can never be
  opened, by anyone.** Keep a copy offline (password manager and a written copy).
* never commit a backup, a dump, or the passphrase to the repository.

## One-time setup

Add two repository secrets (Settings > Secrets and variables > Actions):

| Secret | Value |
|---|---|
| `BACKUP_DATABASE_URL` | the production connection string. Prefer a **read-only** Neon role created just for backups. |
| `BACKUP_PASSPHRASE` | 20+ random characters, e.g. `openssl rand -base64 32` |

Then run the workflow once by hand and confirm it is green and an artifact appears.

## Restoring

**Always restore into a new, empty database first, never over production.**

1. Download the artifact (Actions > the run > Artifacts) and unzip it.
2. Create an empty target database (a new Neon branch or project is ideal) and
   export its connection string as `TARGET_URL`.
3. Decrypt and restore:

   ```bash
   printf '%s' "$BACKUP_PASSPHRASE" \
     | gpg --batch --pinentry-mode loopback --passphrase-fd 0 -d melodex-<stamp>.dump.gpg \
     | pg_restore --no-owner --exit-on-error --dbname="$TARGET_URL"
   ```

   Use a `pg_restore` at least as new as the server (Neon runs PostgreSQL 18).
4. Check it before trusting it:

   ```sql
   select count(*) from users;
   select count(*) from transactions;
   select sum(balance) from users;      -- compare with what you expect
   select sum(amount) from transactions;
   ```
5. To bring the app back, point `DATABASE_URL` on the Render API service at the
   restored database and deploy. Env changes need a manual deploy trigger.

Restoring a single table or a few rows instead of everything: restore into a
scratch database as above, then copy just what you need.

## Test the restore

A backup nobody has restored is a guess. Do the steps above into a scratch
database **at least once a quarter**, and after any schema change.

## Costs and limits

* The backup is currently about 120 KB encrypted, so storage is negligible.
* The repository is private, so the nightly job uses your monthly GitHub Actions
  minutes (about one minute a night).
* Artifacts expire after 90 days. For longer retention, copy a monthly one to
  storage you control.
* Anyone with write access to the repository could read the secrets by editing the
  workflow. Keep repository access tight.
