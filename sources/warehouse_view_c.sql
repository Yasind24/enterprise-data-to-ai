-- SIMULATED artifact: a warehouse view written for this demo.
-- Owner: finance reporting. Used by the monthly regulatory pack.
CREATE VIEW reporting.v_active_customers AS
SELECT COUNT(DISTINCT account_id) AS active_customers
FROM service_points
WHERE status = 'active'
  AND is_test_account = FALSE;
