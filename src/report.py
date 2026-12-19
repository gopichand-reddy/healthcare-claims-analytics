"""Run the audit and quality measures, then write tables, charts and safe extracts."""
import json
from pathlib import Path

import matplotlib.pyplot as plt

from src.deidentify import (
    deidentify_events,
    deidentify_members,
    get_key,
    suppress_small_cells,
)
from src.warehouse import audit_accuracy, connect, run_model

ROOT = Path(__file__).resolve().parents[1]
REPORTS, EXTRACTS = ROOT / "reports", ROOT / "data" / "bi_extracts"
INK, MUTED, GRID, BLUE = "#191919", "#666666", "#e6e6e6", "#257de0"
plt.switch_backend("Agg")
plt.rcParams.update({
    "font.size": 10, "text.color": INK, "axes.edgecolor": GRID, "axes.labelcolor": MUTED,
    "xtick.color": MUTED, "ytick.color": INK, "axes.spines.top": False,
    "axes.spines.right": False, "axes.spines.bottom": False, "grid.color": GRID,
    "axes.axisbelow": True, "axes.titlelocation": "left", "axes.titleweight": "bold",
    "axes.titlesize": 12, "axes.titlepad": 12, "figure.dpi": 150, "savefig.bbox": "tight",
})
RULE_NAMES = {"duplicate": "Duplicate claim", "overpayment": "Paid above contract",
              "place_of_service": "Wrong place of service", "not_covered": "Member not covered"}


def bar_chart(labels, values, texts, title, filename):
    fig, ax = plt.subplots(figsize=(7, 0.55 * len(labels) + 1.1))
    bars = ax.barh(labels, values, height=0.45, color=BLUE)
    ax.bar_label(bars, texts, padding=4, color=INK)
    ax.invert_yaxis()
    ax.set_xticks([])
    ax.tick_params(length=0)
    ax.set_title(title)
    fig.savefig(REPORTS / filename)


def plot_emergency_visits(utilization):
    """Small multiples: one panel per region, with the other regions in gray for context."""
    table = utilization.pivot(index="quarter", columns="region", values="ed_visits_per_1000")
    fig, axes = plt.subplots(1, len(table.columns), figsize=(10, 2.8), sharey=True)
    for ax, region in zip(axes, table.columns):
        ax.plot(table.index, table.drop(columns=region), color="#cfcfcf", lw=1)
        ax.plot(table.index, table[region], color=BLUE, lw=2)
        ax.set_title(region, fontsize=10, pad=6)
        ax.set_ylim(0)
        ax.grid(True, axis="y")
        ax.spines["left"].set_visible(False)
        ax.tick_params(length=0)
        ax.set_xticks([table.index[i] for i in (0, 4, 8)], ["2023", "2024", "2025"])
    fig.suptitle("Emergency visits per 1,000 member-months, by quarter",
                 x=0.12, y=1.06, ha="left", weight="bold")
    fig.savefig(REPORTS / "emergency_visits.png")


def write_bi_extracts(con, readmissions):
    """Row-level files for Tableau or Power BI, with identifiers removed."""
    EXTRACTS.mkdir(parents=True, exist_ok=True)
    key = get_key()
    deidentify_members(con.table("members").df(), key, "2025-12-31").to_csv(
        EXTRACTS / "members.csv", index=False)
    deidentify_events(con.table("clean_claims").df(), key, ["service_date", "received_date"],
                      drop=["claim_id"]).to_csv(EXTRACTS / "claims.csv", index=False)
    deidentify_events(readmissions, key, ["admit_date", "discharge_date"],
                      drop=["admission_id"]).to_csv(EXTRACTS / "admissions.csv", index=False)


def main():
    REPORTS.mkdir(exist_ok=True)
    con = connect()
    accuracy = audit_accuracy(con)
    utilization = run_model(con, "utilization")
    readmissions = run_model(con, "readmissions")
    gaps = run_model(con, "care_gaps")

    by_group = suppress_small_cells(
        readmissions.groupby(["age_group", "has_diabetes"]).agg(
            stays=("admission_id", "size"), readmission_rate=("readmitted_30d", "mean"),
            avg_length_of_stay=("length_of_stay", "mean"),
            avg_cost=("paid_amount", "mean")).reset_index(),
        "stays", ["readmission_rate", "avg_length_of_stay", "avg_cost"])
    gap_summary = (gaps.groupby("measure").agg(
        eligible=("member_id", "size"), need_follow_up=("has_gap", "sum"),
        gap_rate=("has_gap", "mean")).sort_values("gap_rate", ascending=False).reset_index())

    tables = {"claim_audit_accuracy": accuracy, "utilization": utilization,
              "readmissions_by_group": by_group, "care_gaps": gap_summary}
    for name, frame in tables.items():
        frame.to_csv(REPORTS / f"{name}.csv", index=False, float_format="%.4f")
    write_bi_extracts(con, readmissions)

    claims = con.table("claims").df()
    flagged = con.execute("SELECT COUNT(DISTINCT claim_id) FROM audit").fetchone()[0]
    summary = {
        "members": con.execute("SELECT COUNT(*) FROM members").fetchone()[0],
        "claims": len(claims),
        "total_paid": round(float(claims["paid_amount"].sum()), 2),
        "claims_flagged": flagged,
        "amount_at_risk_by_rule_sum": round(float(accuracy["amount_at_risk"].sum()), 2),
        "index_stays": len(readmissions),
        "readmission_rate_30d": round(float(readmissions["readmitted_30d"].mean()), 4),
    }
    (REPORTS / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")

    bar_chart(accuracy["rule"].map(RULE_NAMES), accuracy["amount_at_risk"],
              [f"${v:,.0f}" for v in accuracy["amount_at_risk"]],
              "Payments to review, by audit rule", "claim_audit.png")
    bar_chart(gap_summary["measure"], gap_summary["gap_rate"],
              [f"{v:.0%}" for v in gap_summary["gap_rate"]],
              "Eligible members with no screening on file", "care_gaps.png")
    plot_emergency_visits(utilization)

    print(json.dumps(summary, indent=2))
    for frame in (accuracy, by_group, gap_summary, utilization.tail(4)):
        print(frame.to_string(index=False, float_format="%.3f"), "\n")


if __name__ == "__main__":
    main()
