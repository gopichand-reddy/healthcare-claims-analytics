-- All-cause 30-day readmissions. Each discharge is an index stay; stays without 30 days of
-- follow-up (end of data or end of coverage) are excluded because their outcome is unknown.
WITH stays AS (
    SELECT
        a.*, m.region, m.has_diabetes, m.coverage_end,
        DATE_DIFF('year', m.birth_date, a.admit_date)
            - (STRFTIME(a.admit_date, '%m%d') < STRFTIME(m.birth_date, '%m%d'))::INT AS age,
        LEAD(a.admit_date) OVER (
            PARTITION BY a.member_id ORDER BY a.admit_date, a.admission_id
        ) AS next_admit
    FROM admissions a
    JOIN members m USING (member_id)
)
SELECT
    admission_id, member_id, admit_date, discharge_date, paid_amount, region, has_diabetes,
    CASE WHEN age < 45 THEN '18-44' WHEN age < 65 THEN '45-64'
         WHEN age < 75 THEN '65-74' ELSE '75+' END AS age_group,
    DATE_DIFF('day', admit_date, discharge_date) AS length_of_stay,
    COALESCE(DATE_DIFF('day', discharge_date, next_admit) <= 30, FALSE)::INT AS readmitted_30d
FROM stays
WHERE discharge_date + INTERVAL 30 DAY <= coverage_end
ORDER BY admission_id;
