# Healthcare claims analytics: payment audit, readmissions and care gaps

SQL audit of medical claims for billing errors, plus utilization, 30-day readmission and preventive care measures. Built with SQL (DuckDB) and Python.

> All data is synthetic: 12,000 simulated members and 104,461 claims. It contains no real patient information, and the rates below are not real-world estimates.

![Payments to review](reports/claim_audit.png)

## Findings

The simulation plants billing errors and records them separately, so the audit can be scored. Every claim flagged was a planted error.

| Audit rule | Claims flagged | Planted errors found | Amount to review |
|---|---|---|---|
| Duplicate claim | 919 | 89% | $86,172 |
| Wrong place of service | 618 | 100% | $56,570 |
| Member not covered | 515 | 100% | $45,844 |
| Paid above contract | 806 | 98% | $35,926 |

- **The duplicate rule misses resubmissions whose date is off by a day.** It matches on exact service date, so a fuzzy date match would be the next improvement.
- **Members with diabetes return to hospital more often** in every age group, for example 20.5% against 9.2% at ages 45 to 64. The overall 30-day rate is 12.8%.

![Emergency visits](reports/emergency_visits.png)

## What is in the repository

| Path | Purpose |
|---|---|
| `sql/claim_audit.sql` | Duplicate, overpayment, place-of-service and coverage rules |
| `sql/readmissions.sql` | 30-day readmissions by stay |
| `sql/utilization.sql` | Emergency and inpatient use per 1,000 member-months |
| `sql/care_gaps.sql` | Members due for screening |
| `src/deidentify.py` | Pseudonyms, date shifting, age cap, ZIP3, small-group suppression |
| `src/report.py` | Runs everything and writes tables, charts and extracts |

## Run it

```bash
pip install -r requirements.txt
python -m src.report      # builds the data, reports and extracts
python -m pytest          # runs the tests
```

De-identified files for Tableau or Power BI are written to `data/bi_extracts/`. Set the `DEID_KEY` environment variable to keep pseudonyms stable between runs; otherwise each run uses a new random key.

## Limits

- The care gap rules are simplified and **are not certified HEDIS logic**. Colonoscopies count for ten years, but the data covers three, so the colorectal gap (77%) is overstated.
- Readmissions are all-cause and do not exclude planned stays. Stays without 30 days of follow-up are left out.
- The de-identification follows ideas from HIPAA Safe Harbor but is a demonstration. Shifted dates would need expert review before real use.
