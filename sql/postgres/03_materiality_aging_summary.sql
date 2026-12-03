-- PostgreSQL SQL Variant: Stage 5/7 Materiality & SLA Aging Summary

SELECT materiality_tier,
       status,
       aging_bucket,
       COUNT(*) AS exception_count,
       ROUND(SUM(abs_variance_usd)::NUMERIC, 2) AS gross_variance_usd,
       ROUND(SUM(variance_usd)::NUMERIC, 2) AS net_variance_usd,
       SUM(CASE WHEN sla_breached THEN 1 ELSE 0 END) AS sla_breached_count
FROM trace.exception_register
GROUP BY materiality_tier, status, aging_bucket
ORDER BY materiality_tier, gross_variance_usd DESC;
