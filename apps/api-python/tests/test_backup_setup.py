"""The backup must stay safe, complete and honest.

These read the workflow, script and docs (no network, no database) and fail the
build if someone weakens a protection that customer data depends on.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = (ROOT / ".github/workflows/database-backup.yml").read_text(encoding="utf-8")
SCRIPT = (ROOT / "scripts/backup-database.sh").read_text(encoding="utf-8")
ROLE_SQL = (ROOT / "scripts/create-backup-role.sql").read_text(encoding="utf-8")
GUIDE = (ROOT / "docs/BACKUP-AND-RESTORE.md").read_text(encoding="utf-8")


def test_it_runs_nightly_and_can_be_run_by_hand():
    assert re.search(r'cron:\s*"\d+ \d+ \* \* \*"', WORKFLOW)
    assert "workflow_dispatch" in WORKFLOW


def test_secrets_come_from_github_secrets_never_the_file():
    assert "secrets.BACKUP_DATABASE_URL" in WORKFLOW and "secrets.BACKUP_PASSPHRASE" in WORKFLOW
    assert not re.search(r"postgres(ql)?://[^\s$]*:[^\s$@]+@", WORKFLOW + SCRIPT + GUIDE + ROLE_SQL), "a connection string with a password is committed"


def test_the_workflow_needs_no_write_permission():
    assert re.search(r"permissions:\s*\n\s*contents: read", WORKFLOW)


def test_the_client_is_at_least_as_new_as_neons_server():
    """pg_dump refuses a server newer than itself. Neon runs PostgreSQL 18."""
    versions = [int(v) for v in re.findall(r"postgresql-client-(\d+)", WORKFLOW)]
    assert versions and min(versions) >= 18


def test_only_an_encrypted_file_is_uploaded():
    assert "backup-out/*.gpg" in WORKFLOW
    assert ".dump\n" not in WORKFLOW.split("upload-artifact")[1]


def test_the_dump_is_encrypted_with_aes256_and_plaintext_is_always_removed():
    assert "AES256" in SCRIPT and "--symmetric" in SCRIPT
    assert re.search(r"trap cleanup EXIT", SCRIPT)
    assert "shred" in SCRIPT


def test_login_tokens_and_counters_are_not_backed_up():
    assert "--exclude-table-data=public.sessions" in SCRIPT
    assert "--exclude-table-data=public.api_rate_limits" in SCRIPT


def test_the_script_checks_its_own_output():
    for table in ("users", "transactions", "data_plans", "providers"):
        assert table in SCRIPT
    assert "pg_restore --list" in SCRIPT and "has no rows" in SCRIPT
    assert "set -euo pipefail" in SCRIPT


def test_a_weak_passphrase_is_refused():
    assert "-ge 20" in WORKFLOW


def test_the_backup_role_is_read_only():
    body = re.sub(r"--.*", "", ROLE_SQL)
    assert "GRANT SELECT" in body
    for word in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "DROP", "ALL PRIVILEGES", "SUPERUSER", "CREATEDB", "CREATEROLE"):
        assert word not in body.upper().replace("ALTER DEFAULT PRIVILEGES", ""), word
    assert "CHANGE_ME" in ROLE_SQL, "the placeholder password must never be a real one"


def test_the_guide_covers_restore_and_the_passphrase_warning():
    for phrase in ("pg_restore", "new, empty database", "Without it a backup can never be", "6 hours"):
        assert phrase in GUIDE
