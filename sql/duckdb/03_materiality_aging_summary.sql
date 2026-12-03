-- DuckDB SQL: Stage 5/7 Materiality Tier & Aging Summary over DuckDB snapshot

SELECT materiality_tier,
       status,
       aging_bucket,
       COUNT(*) AS exception_count,
       ROUND(SUM(abs_variance_usd), 2) AS gross_variance_usd,
       ROUND(SUM(variance_usd), 2) AS net_variance_usd,
       SUM(CASE WHEN sla_breached THEN 1 ELSE 0 END) AS sla_breached_count
FROM latest_exceptions
GROUP BY materiality_tier, status, aging_bucket
ORDER BY materiality_tier, gross_variance_usd DESC;
