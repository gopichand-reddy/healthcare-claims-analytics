-- Flag claims that need review. One row per claim and rule.
WITH enriched AS (
    SELECT
        c.*, f.contract_fee, f.expected_pos, m.coverage_start, m.coverage_end,
        -- Repeat procedures billed with modifier 76 are legitimate, so modifier is in the key.
        ROW_NUMBER() OVER (
            PARTITION BY c.member_id, c.provider_id, c.procedure_code, c.service_date, c.modifier
            ORDER BY c.received_date, c.claim_id
        ) AS copy_number
    FROM claims c
    JOIN fee_schedule f USING (procedure_code)
    JOIN members m USING (member_id)
)
SELECT claim_id, 'duplicate' AS rule, paid_amount AS amount_at_risk
FROM enriched
WHERE copy_number > 1 AND modifier <> '76'
UNION ALL
-- 5% tolerance: smaller differences from the contract are treated as normal variation.
SELECT claim_id, 'overpayment', ROUND(paid_amount - contract_fee, 2)
FROM enriched
WHERE paid_amount > contract_fee * 1.05
UNION ALL
SELECT claim_id, 'place_of_service', paid_amount
FROM enriched
WHERE place_of_service <> expected_pos
UNION ALL
SELECT claim_id, 'not_covered', paid_amount
FROM enriched
WHERE service_date NOT BETWEEN coverage_start AND coverage_end
ORDER BY claim_id, rule;
