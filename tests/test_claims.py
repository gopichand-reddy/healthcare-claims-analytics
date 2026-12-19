import duckdb
import pandas as pd
import pytest

from src.deidentify import (
    deidentify_events,
    deidentify_members,
    shift_days,
    suppress_small_cells,
)
from src.generate_data import generate
from src.warehouse import audit_accuracy, connect, run_model

KEY = b"unit-test-key"


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    return connect(generate(tmp_path_factory.mktemp("data"), n_members=2000, seed=7))


def test_audit_rules_find_most_planted_errors_with_few_false_alarms(con):
    accuracy = audit_accuracy(con).set_index("rule")
    assert set(accuracy.index) == {"duplicate", "overpayment", "place_of_service", "not_covered"}
    assert (accuracy["precision"] > 0.95).all()
    assert (accuracy["recall"] > 0.75).all()


def test_repeat_procedures_with_modifier_76_are_not_duplicates(con):
    flagged = con.execute("""SELECT COUNT(*) FROM audit JOIN claims USING (claim_id)
        WHERE rule = 'duplicate' AND modifier = '76'""").fetchone()[0]
    repeats = con.execute("SELECT COUNT(*) FROM claims WHERE modifier = '76'").fetchone()[0]
    assert repeats > 0 and flagged == 0


def test_readmissions_on_a_hand_worked_example():
    """Returns on day 30 count, day 31 does not, and short follow-up is excluded."""
    small = duckdb.connect()
    small.execute("""CREATE TABLE members AS SELECT * FROM (VALUES
        ('A', DATE '1950-06-15', 'North', 0, DATE '2025-12-31'),
        ('B', DATE '1980-01-01', 'South', 1, DATE '2025-12-31'))
        t(member_id, birth_date, region, has_diabetes, coverage_end)""")
    small.execute("""CREATE TABLE admissions AS SELECT * FROM (VALUES
        ('A1', 'A', DATE '2025-01-01', DATE '2025-01-05', 100.0),
        ('A2', 'A', DATE '2025-02-04', DATE '2025-02-06', 100.0),
        ('B1', 'B', DATE '2025-03-01', DATE '2025-03-02', 100.0),
        ('B2', 'B', DATE '2025-04-02', DATE '2025-04-03', 100.0),
        ('B3', 'B', DATE '2025-12-20', DATE '2025-12-22', 100.0))
        t(admission_id, member_id, admit_date, discharge_date, paid_amount)""")
    out = run_model(small, "readmissions").set_index("admission_id")
    assert out["readmitted_30d"].to_dict() == {"A1": 1, "A2": 0, "B1": 0, "B2": 0}
    assert out.loc["A1", "age_group"] == "65-74"
    assert out.loc["B1", "age_group"] == "45-64"


def test_generated_stays_never_overlap(con):
    overlaps = con.execute("""SELECT COUNT(*) FROM admissions a JOIN admissions b
        ON a.member_id = b.member_id AND a.admission_id < b.admission_id
        AND a.admit_date <= b.discharge_date AND b.admit_date <= a.discharge_date""").fetchone()[0]
    assert overlaps == 0


def test_utilization_counts_every_clean_emergency_visit(con):
    expected = con.execute("""SELECT COUNT(*) FROM clean_claims
        WHERE procedure_code IN ('99283', '99284')""").fetchone()[0]
    assert run_model(con, "utilization")["ed_visits"].sum() == expected


def test_care_gap_population_follows_the_rules(con):
    gaps = run_model(con, "care_gaps").merge(con.table("members").df(), on="member_id")
    assert (gaps.loc[gaps["measure"].str.startswith("Breast"), "sex"] == "F").all()
    assert (gaps.loc[gaps["measure"].str.startswith("Diabetes"), "has_diabetes"] == 1).all()
    assert (gaps["last_service_date"].isna() == (gaps["has_gap"] == 1)).all()


def test_deidentified_members_hold_no_direct_identifiers(con):
    members = con.table("members").df()
    safe = deidentify_members(members, KEY, "2025-12-31")
    assert not {"member_id", "full_name", "birth_date", "zip_code"} & set(safe.columns)
    assert not set(members["member_id"]) & set(safe["person_key"])
    assert safe["person_key"].is_unique
    assert safe["age"].max() <= 90
    assert (safe["zip3"].str.len() == 3).all()


def test_date_shift_hides_dates_but_keeps_intervals():
    events = pd.DataFrame({"member_id": ["A", "A", "B"], "service_date": pd.to_datetime(
        ["2025-01-01", "2025-01-11", "2025-01-01"])})
    out = deidentify_events(events, KEY, ["service_date"])
    assert (out["service_date"] != events["service_date"]).all()
    assert (out["service_date"][1] - out["service_date"][0]).days == 10
    shifts = [shift_days(KEY, f"M{i}") for i in range(5000)]
    assert 0 not in shifts and min(shifts) >= -182 and max(shifts) <= 182


def test_small_groups_are_suppressed():
    out = suppress_small_cells(pd.DataFrame({"n": [10, 11], "rate": [0.5, 0.4]}), "n", ["rate"])
    assert out["rate"].isna().tolist() == [True, False]
    assert out["n"].isna().tolist() == [True, False]
