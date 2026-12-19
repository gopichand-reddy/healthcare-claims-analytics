-- Members due for preventive care, measured for calendar year 2025.
-- These are simplified screening rules modelled on common quality measures. They are not
-- certified HEDIS logic: clinical exclusions and alternative tests are left out.
WITH eligible AS (
    SELECT
        *, DATE_DIFF('year', birth_date, DATE '2025-12-31') AS age
    FROM members
    WHERE coverage_start <= DATE '2025-01-01' AND coverage_end >= DATE '2025-12-31'
),
measures AS (
    SELECT member_id, region, 'Breast cancer screening' AS measure,
           '77067' AS procedure_code, DATE '2023-10-01' AS window_start
    FROM eligible
    WHERE sex = 'F' AND age BETWEEN 52 AND 74
    UNION ALL
    -- A colonoscopy counts for ten years, but this dataset only holds three.
    SELECT member_id, region, 'Colorectal cancer screening', '45378', DATE '2023-01-01'
    FROM eligible
    WHERE age BETWEEN 46 AND 75
    UNION ALL
    SELECT member_id, region, 'Diabetes A1c test', '83036', DATE '2025-01-01'
    FROM eligible
    WHERE has_diabetes = 1 AND age BETWEEN 18 AND 75
)
SELECT
    q.measure, q.member_id, q.region,
    MAX(c.service_date) AS last_service_date,
    (COUNT(c.claim_id) = 0)::INT AS has_gap
FROM measures q
LEFT JOIN clean_claims c
  ON c.member_id = q.member_id
 AND c.procedure_code = q.procedure_code
 AND c.service_date BETWEEN q.window_start AND DATE '2025-12-31'
GROUP BY q.measure, q.member_id, q.region
ORDER BY q.measure, q.member_id;
