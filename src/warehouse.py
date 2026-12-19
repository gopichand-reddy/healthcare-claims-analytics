"""Load the source files into DuckDB, audit the claims and run the SQL models."""
from pathlib import Path

import duckdb

from src.generate_data import DATA_DIR, generate

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
TABLES = ("members", "claims", "admissions", "fee_schedule", "error_labels")


def run_model(con, name):
    """Run sql/<name>.sql and return a DataFrame."""
    return con.execute((SQL_DIR / f"{name}.sql").read_text(encoding="utf-8")).df()


def connect(data_dir=DATA_DIR):
    data_dir = Path(data_dir)
    if not all((data_dir / f"{t}.csv").exists() for t in TABLES):
        generate(data_dir)
    con = duckdb.connect()
    for table in TABLES:
        path = (data_dir / f"{table}.csv").as_posix().replace("'", "''")
        # Codes such as place of service are identifiers, so they stay as text.
        types = {"members": "{'zip_code': 'VARCHAR'}",
                 "claims": "{'procedure_code': 'VARCHAR', 'place_of_service': 'VARCHAR', "
                           "'modifier': 'VARCHAR'}",
                 "fee_schedule": "{'procedure_code': 'VARCHAR', 'expected_pos': 'VARCHAR'}"}
        option = f", types = {types[table]}" if table in types else ""
        con.execute(f"CREATE TABLE {table} AS SELECT * FROM read_csv('{path}'{option})")
    con.execute("UPDATE claims SET modifier = '' WHERE modifier IS NULL")
    audit_sql = (SQL_DIR / "claim_audit.sql").read_text(encoding="utf-8")
    con.execute(f"CREATE TABLE audit AS {audit_sql}")
    # Duplicates and uncovered services would distort utilization and screening results.
    con.execute("""CREATE VIEW clean_claims AS SELECT * FROM claims WHERE claim_id NOT IN (
        SELECT claim_id FROM audit WHERE rule IN ('duplicate', 'not_covered'))""")
    return con


def audit_accuracy(con):
    """Compare flagged claims with the planted errors, by rule."""
    return con.execute("""
        SELECT COALESCE(a.rule, l.error) AS rule,
               COUNT(a.claim_id) AS flagged,
               COUNT(l.claim_id) AS planted,
               COUNT(*) FILTER (a.claim_id IS NOT NULL AND l.claim_id IS NOT NULL)
                   / NULLIF(COUNT(a.claim_id), 0) AS precision,
               COUNT(*) FILTER (a.claim_id IS NOT NULL AND l.claim_id IS NOT NULL)
                   / NULLIF(COUNT(l.claim_id), 0) AS recall,
               COALESCE(SUM(a.amount_at_risk), 0) AS amount_at_risk
        FROM audit a FULL JOIN error_labels l ON a.claim_id = l.claim_id AND a.rule = l.error
        GROUP BY 1 ORDER BY amount_at_risk DESC""").df()
