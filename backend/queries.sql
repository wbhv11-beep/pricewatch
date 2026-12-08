-- Queries to show the database in pgAdmin: right-click the "pricewatch" database -> Query Tool,
-- paste ONE query at a time and press F5.

-- 1) The tables and their columns (information_schema is PostgreSQL's own catalogue)
SELECT table_name, column_name, data_type
FROM information_schema.columns
WHERE table_schema = 'public'
ORDER BY table_name, ordinal_position;

-- 2) A user's price history: 4 tables joined (users -> plans -> vendors, plans -> price_events)
SELECT u.email, v.name AS vendor, p.plan_name, p.billing_period,
       e.event_date, e.old_price, e.new_price, e.event_type, e.source
FROM price_events e
JOIN plans   p ON p.id = e.plan_id
JOIN vendors v ON v.id = p.vendor_id
JOIN users   u ON u.id = p.user_id
ORDER BY v.name, e.event_date;

-- 3) Months between consecutive price events (the data the forecast model uses) - window function LAG
SELECT vendor, plan, event_date, event_type,
       ROUND((event_date - LAG(event_date) OVER (PARTITION BY vendor, plan, billing_period ORDER BY event_date)) / 30.4375, 1)
         AS months_since_previous_event
FROM market_events
WHERE event_type <> 'cut'
ORDER BY vendor, plan, event_date;

-- 4) How many hikes per vendor and the average percentage increase (public dataset)
SELECT vendor, COUNT(*) AS hikes,
       ROUND(AVG((new_price - old_price) * 100.0 / old_price)::numeric, 1) AS avg_percent_increase
FROM market_events
WHERE event_type IN ('increase', 'restructure_increase') AND old_price IS NOT NULL
GROUP BY vendor
ORDER BY hikes DESC;

-- 5) Which emails were processed? There is NO column that could hold email text.
SELECT * FROM processed_emails;
SELECT column_name, data_type FROM information_schema.columns
WHERE table_name = 'processed_emails' ORDER BY ordinal_position;

-- 6) Forecast results and alerts
SELECT v.name AS vendor, p.plan_name, ROUND(f.r12::numeric, 3) AS risk_12_months, f.band, f.pred_date, ROUND(f.pred_price::numeric) AS predicted_price
FROM forecasts f JOIN plans p ON p.id = f.plan_id JOIN vendors v ON v.id = p.vendor_id
ORDER BY f.r12 DESC;
SELECT alert_type, message FROM alerts;

-- 7) Foreign keys with ON DELETE CASCADE: deleting a user deletes all their data (try it on the demo user!)
-- DELETE FROM users WHERE email = 'demo@pricewatch.local';
-- SELECT (SELECT COUNT(*) FROM plans) AS plans, (SELECT COUNT(*) FROM price_events) AS events, (SELECT COUNT(*) FROM forecasts) AS forecasts;
