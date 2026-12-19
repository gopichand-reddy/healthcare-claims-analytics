"""Simulate members, coverage and medical claims, with known billing errors planted.

No real patient data is used. Planted errors are recorded in error_labels.csv, which the
audit rules never read; it exists only to measure how many errors the rules catch.
"""
from pathlib import Path

import numpy as np
import pandas as pd

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
START, END = pd.Timestamp("2023-01-01"), pd.Timestamp("2025-12-31")
DAYS = (END - START).days + 1

# code, description, contracted fee, place of service, share of routine claims
SERVICES = pd.DataFrame([
    ("99213", "Office visit, low complexity", 92.0, "11", 0.30),
    ("99214", "Office visit, moderate complexity", 131.0, "11", 0.22),
    ("80053", "Metabolic panel", 14.5, "81", 0.15),
    ("83036", "Hemoglobin A1c test", 13.0, "81", 0.07),
    ("93000", "Electrocardiogram", 21.0, "11", 0.06),
    ("71046", "Chest X-ray", 34.0, "22", 0.06),
    ("77067", "Screening mammogram", 138.0, "22", 0.05),
    ("45378", "Colonoscopy", 385.0, "22", 0.03),
    ("99283", "Emergency visit, moderate", 148.0, "23", 0.04),
    ("99284", "Emergency visit, high", 252.0, "23", 0.02),
], columns=["procedure_code", "description", "contract_fee", "expected_pos", "weight"])
REGIONS = {"North": "402", "South": "421", "East": "405", "West": "420"}


def make_members(rng, n):
    age = np.clip(rng.normal(61, 15, n), 18, 97).astype(int)
    birth = END - pd.to_timedelta(age * 365.25 + rng.integers(0, 365, n), unit="D")
    region = rng.choice(list(REGIONS), n, p=[0.3, 0.25, 0.25, 0.2])
    diabetic = rng.random(n) < np.clip((age - 25) / 220, 0.02, 0.3)
    start = START + pd.to_timedelta(np.where(rng.random(n) < 0.75, 0, rng.integers(0, 700, n)), unit="D")
    early_exit = rng.random(n) < 0.15
    end = np.where(early_exit, start + pd.to_timedelta(rng.integers(120, 1000, n), unit="D"), END)
    return pd.DataFrame({
        "member_id": [f"M{i:06d}" for i in range(1, n + 1)],
        "full_name": [f"Test Member {i}" for i in range(1, n + 1)],
        "birth_date": birth.normalize(),
        "sex": rng.choice(["F", "M"], n, p=[0.53, 0.47]),
        "zip_code": [REGIONS[r] + f"{z:02d}" for r, z in zip(region, rng.integers(1, 60, n))],
        "region": region,
        "has_diabetes": diabetic.astype(int),
        "coverage_start": start,
        "coverage_end": np.minimum(pd.to_datetime(end), END),
    })


def make_routine_claims(rng, members):
    visits = rng.poisson(8 + 5 * members["has_diabetes"])
    rows = members.loc[members.index.repeat(visits)].reset_index(drop=True)
    n = len(rows)
    code = rng.choice(len(SERVICES), n, p=SERVICES["weight"])
    span = (rows["coverage_end"] - rows["coverage_start"]).dt.days.to_numpy()
    claims = pd.DataFrame({
        "member_id": rows["member_id"],
        "provider_id": [f"P{i:04d}" for i in rng.integers(1, 301, n)],
        "service_date": rows["coverage_start"] + pd.to_timedelta(
            (rng.random(n) * (span + 1)).astype(int), unit="D"),
        "procedure_code": SERVICES["procedure_code"].to_numpy()[code],
        "place_of_service": SERVICES["expected_pos"].to_numpy()[code],
        "modifier": "",
        "paid_amount": SERVICES["contract_fee"].to_numpy()[code],
    })
    mammogram_for_male = (claims["procedure_code"] == "77067") & (rows["sex"] == "M")
    claims = claims[~mammogram_for_male].reset_index(drop=True)
    # Small legitimate differences from the contract, such as rounding and geography.
    claims["paid_amount"] = (claims["paid_amount"] * rng.normal(1, 0.012, len(claims))).round(2)
    # Genuine same-day repeat services carry modifier 76 and must not be called duplicates.
    repeats = claims.sample(frac=0.004, random_state=int(rng.integers(1e9))).assign(modifier="76")
    return pd.concat([claims, repeats], ignore_index=True)


def plant_errors(rng, claims):
    """Return claims with billing errors added, plus a label for each affected claim."""
    claims = claims.copy()
    claims["error"] = ""
    plain = claims.index[claims["modifier"] == ""].to_numpy()
    picked = rng.permutation(plain)
    n = len(plain)
    sizes = [int(n * share) for share in (0.010, 0.008, 0.006, 0.005)]
    dup, over, pos, late = np.split(picked[:sum(sizes)], np.cumsum(sizes)[:-1])

    claims.loc[over, "paid_amount"] = (
        claims.loc[over, "paid_amount"] * rng.uniform(1.04, 1.9, len(over))).round(2)
    claims.loc[over, "error"] = "overpayment"
    wrong = np.where(claims.loc[pos, "place_of_service"] == "23", "11", "23")
    claims.loc[pos, "place_of_service"] = wrong
    claims.loc[pos, "error"] = "place_of_service"
    claims.loc[late, "error"] = "not_covered"

    copies = claims.loc[dup].assign(error="duplicate")
    # Some resubmissions arrive with the date off by a day, so an exact match misses them.
    shifted = rng.random(len(copies)) < 0.12
    copies.loc[shifted, "service_date"] += pd.Timedelta(days=1)
    return pd.concat([claims, copies], ignore_index=True)


def move_outside_coverage(rng, claims, members):
    late = claims["error"] == "not_covered"
    ends = claims.loc[late, "member_id"].map(members.set_index("member_id")["coverage_end"])
    claims.loc[late, "service_date"] = ends + pd.to_timedelta(rng.integers(5, 60, late.sum()), unit="D")
    return claims


def number_by_received_date(rng, claims):
    """Order claims as a payer receives them. Resubmissions arrive after the original."""
    lag = rng.integers(1, 21, len(claims)) + np.where(
        claims["error"] == "duplicate", rng.integers(21, 60, len(claims)), 0)
    claims["received_date"] = claims["service_date"] + pd.to_timedelta(lag, unit="D")
    return claims.sort_values("received_date", kind="stable", ignore_index=True)


def make_admissions(rng, members):
    """Inpatient stays, some followed by a return within 30 days."""
    rate = 0.16 + 0.16 * members["has_diabetes"] + 0.004 * np.clip(
        (END - members["birth_date"]).dt.days / 365.25 - 60, 0, 40)
    rows = []
    for m, count in zip(members.itertuples(), rng.poisson(rate)):
        free_from = m.coverage_start
        for day in np.sort(rng.integers(0, (m.coverage_end - m.coverage_start).days + 1, count)):
            admit = m.coverage_start + pd.Timedelta(days=int(day))
            chance = 0.11 + 0.07 * m.has_diabetes
            while admit >= free_from:
                discharge = admit + pd.Timedelta(days=int(rng.geometric(0.24)))
                if discharge > m.coverage_end:
                    break
                cost = 2600 + 2150 * (discharge - admit).days * rng.lognormal(0, 0.2)
                rows.append((m.member_id, admit, discharge, round(cost, 2)))
                free_from = discharge + pd.Timedelta(days=1)
                if rng.random() > chance:
                    break
                admit = discharge + pd.Timedelta(days=int(rng.integers(2, 30)))
    out = pd.DataFrame(rows, columns=["member_id", "admit_date", "discharge_date", "paid_amount"])
    out.insert(0, "admission_id", [f"A{i:06d}" for i in range(1, len(out) + 1)])
    return out


def generate(data_dir=DATA_DIR, n_members=12_000, seed=42):
    rng = np.random.default_rng(seed)
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    members = make_members(rng, n_members)
    claims = plant_errors(rng, make_routine_claims(rng, members))
    claims = move_outside_coverage(rng, claims, members)
    claims = number_by_received_date(rng, claims)
    claims.insert(0, "claim_id", [f"C{i:07d}" for i in range(1, len(claims) + 1)])

    claims.loc[claims["error"] != "", ["claim_id", "error"]].to_csv(
        data_dir / "error_labels.csv", index=False)
    claims.drop(columns="error").to_csv(data_dir / "claims.csv", index=False)
    members.to_csv(data_dir / "members.csv", index=False)
    make_admissions(rng, members).to_csv(data_dir / "admissions.csv", index=False)
    SERVICES.drop(columns="weight").to_csv(data_dir / "fee_schedule.csv", index=False)
    return data_dir


if __name__ == "__main__":
    print(f"Wrote data to {generate()}")
