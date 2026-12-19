-- Emergency visits and inpatient stays per 1,000 member-months, by region and quarter.
-- Member-months are the denominator, so regions and periods of different size compare fairly.
WITH months AS (
    SELECT UNNEST(GENERATE_SERIES(DATE '2023-01-01', DATE '2025-12-01', INTERVAL 1 MONTH)) AS month
),
exposure AS (
    SELECT DATE_TRUNC('quarter', mo.month) AS quarter, m.region, COUNT(*) AS member_months
    FROM months mo
    JOIN members m
      ON m.coverage_start <= LAST_DAY(mo.month) AND m.coverage_end >= mo.month
    GROUP BY ALL
),
emergency AS (
    SELECT DATE_TRUNC('quarter', c.service_date) AS quarter, m.region, COUNT(*) AS visits
    FROM clean_claims c
    JOIN members m USING (member_id)
    WHERE c.procedure_code IN ('99283', '99284')
    GROUP BY ALL
),
inpatient AS (
    SELECT DATE_TRUNC('quarter', a.admit_date) AS quarter, m.region,
           COUNT(*) AS stays, SUM(a.paid_amount) AS inpatient_paid
    FROM admissions a
    JOIN members m USING (member_id)
    GROUP BY ALL
)
SELECT
    e.quarter, e.region, e.member_months,
    COALESCE(v.visits, 0) AS ed_visits,
    COALESCE(i.stays, 0) AS inpatient_stays,
    1000.0 * COALESCE(v.visits, 0) / e.member_months AS ed_visits_per_1000,
    1000.0 * COALESCE(i.stays, 0) / e.member_months AS stays_per_1000,
    COALESCE(i.inpatient_paid, 0) / e.member_months AS inpatient_cost_pmpm
FROM exposure e
LEFT JOIN emergency v USING (quarter, region)
LEFT JOIN inpatient i USING (quarter, region)
ORDER BY e.quarter, e.region;
