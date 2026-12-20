"""Supabase/PgBouncer transaction poolers break psycopg's automatic prepared
statements. The production engine must keep them switched off."""
from pathlib import Path


def test_postgres_engine_disables_prepared_statements():
    source = (Path(__file__).resolve().parents[1] / "app" / "database.py").read_text()
    assert '"prepare_threshold": None' in source
    # keepalives that stop idle sockets being dropped must stay
    assert '"keepalives": 1' in source
