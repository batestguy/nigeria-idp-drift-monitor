-- Gold: one row per survey series, round and area, with its change and change score.
-- Input: tables `idp` and `idp_reason` from silver, and the policy as variables.
-- The rules and their evidence are in docs/threshold-policy.md.

-- Rounds whose figures are not used at one admin level (docs/decision-log.md, 2026-12-19).
CREATE TABLE unusable (operation VARCHAR, round INTEGER, admin_level INTEGER);
INSERT INTO unusable VALUES ('North Central and North West', 9, 2);

-- IOM changed its wording over time, so causes are compared in three groups.
-- A mixed label goes with the first cause it names.
CREATE TABLE causes AS
SELECT
    operation, round, admin_level, admin_code,
    CASE trim(split_part(reason, ';', 1))
        WHEN 'Conflict' THEN 'Conflict and insecurity'
        WHEN 'Conflict/violence' THEN 'Conflict and insecurity'
        WHEN 'Insecurity' THEN 'Conflict and insecurity'
        WHEN 'Natural disaster' THEN 'Natural disaster'
        WHEN 'Other reason' THEN 'Other'
    END AS cause,
    sum(idps) AS idps
FROM idp_reason
GROUP BY ALL;

CREATE TABLE main_causes AS
SELECT
    operation, round, admin_level, admin_code,
    arg_max(cause, (idps, cause)) AS main_cause,
    max(idps) / nullif(sum(idps), 0) AS main_cause_share
FROM causes
GROUP BY ALL;

-- How many local areas reported in each state: a falling total can just mean fewer were reached.
CREATE TABLE coverage AS
SELECT operation, round, state_code, count(*) AS areas_reporting
FROM idp
WHERE admin_level = 2
GROUP BY ALL;

CREATE TABLE changes AS
SELECT
    i.*, m.main_cause, m.main_cause_share, c.areas_reporting,
    lag(i.round) OVER area AS prev_round,
    lag(i.idps) OVER area AS prev_idps,
    i.reporting_date - lag(i.reporting_date) OVER area AS days_since_prev,
    i.idps - lag(i.idps) OVER area AS change,
    -- An area's first figure has no change. Do not shorten this to greatest(lag(...), 1):
    -- greatest() skips NULL, so a first figure would count as a jump from 1 person.
    ln(greatest(i.idps, 1)) - lag(ln(greatest(i.idps, 1))) OVER area AS log_change,
    lag(m.main_cause) OVER area AS prev_main_cause,
    lag(c.areas_reporting) OVER area AS prev_areas_reporting
FROM idp AS i
JOIN main_causes AS m USING (operation, round, admin_level, admin_code)
LEFT JOIN coverage AS c
    ON i.admin_level = 1 AND (c.operation, c.round, c.state_code)
    = (i.operation, i.round, i.state_code)
ANTI JOIN unusable AS u
    ON (u.operation, u.round, u.admin_level) = (i.operation, i.round, i.admin_level)
WINDOW area AS (PARTITION BY i.operation, i.admin_level, i.admin_code ORDER BY i.round);

-- "Wobble" is the typical size of an area's past changes. The round being scored is left out
-- of it, otherwise a big jump would widen its own limit.
CREATE TABLE scored AS
SELECT
    *,
    count(log_change) OVER past AS past_changes,
    greatest(sqrt(avg(log_change ** 2) OVER past), getvariable('min_wobble')) AS wobble
FROM changes
WINDOW past AS (
    PARTITION BY operation, admin_level, admin_code ORDER BY round
    ROWS BETWEEN getvariable('window') PRECEDING AND 1 PRECEDING
);

CREATE TABLE features AS
SELECT
    * EXCLUDE (wobble),
    CASE WHEN past_changes >= getvariable('min_changes') THEN wobble END AS wobble,
    CASE WHEN past_changes >= getvariable('min_changes') THEN log_change / wobble END AS score,
    -- NULL means "not scored", which is not the same as "normal".
    CASE
        WHEN past_changes >= getvariable('min_changes')
            THEN abs(log_change / wobble) > getvariable('wobbles')
                AND abs(change) >= getvariable('min_people')
    END AS alert
FROM scored
ORDER BY operation, round, admin_level, admin_code;

-- What the next round will be compared with: each area's last figure and current wobble.
CREATE TABLE reference AS
SELECT
    operation, admin_level, admin_code, admin_name, state_code, state_name,
    round AS last_round, reporting_date AS last_date, idps AS last_idps,
    main_cause AS last_main_cause, first_round, past_changes,
    CASE
        WHEN past_changes >= getvariable('min_changes')
            THEN greatest(sqrt(mean_square), getvariable('min_wobble'))
    END AS wobble
FROM (
    SELECT
        *,
        coalesce(min(prev_round) OVER recent, round) AS first_round,
        count(log_change) OVER recent AS past_changes,
        avg(log_change ** 2) OVER recent AS mean_square,
        row_number() OVER (
            PARTITION BY operation, admin_level, admin_code ORDER BY round DESC
        ) AS newest
    FROM changes
    WINDOW recent AS (
        PARTITION BY operation, admin_level, admin_code ORDER BY round
        ROWS BETWEEN getvariable('window') - 1 PRECEDING AND CURRENT ROW
    )
)
WHERE newest = 1
ORDER BY operation, admin_level, admin_code;

-- Backtest of two ways to set the expected figure. Every row uses only earlier rounds.
--   last_value: expect the previous figure.
--   trend: previous figure plus the window's trend per day times the days elapsed, with a
--          tolerance that widens with the square root of those days.
-- "last_value_sqrt" is last_value with the same widening, to test that assumption on its own.
CREATE TABLE trend_errors AS
SELECT
    *,
    log_change - days_since_prev * sum(log_change) OVER past / sum(days_since_prev) OVER past
        AS trend_error
FROM scored
WINDOW past AS (
    PARTITION BY operation, admin_level, admin_code ORDER BY round
    ROWS BETWEEN getvariable('window') PRECEDING AND 1 PRECEDING
);

CREATE TABLE tolerances AS
SELECT
    *,
    count(trend_error) OVER past AS past_errors,
    sqrt(days_since_prev * avg(trend_error ** 2 / days_since_prev) OVER past) AS trend_wobble,
    sqrt(days_since_prev * avg(log_change ** 2 / days_since_prev) OVER past) AS sqrt_wobble
FROM trend_errors
WINDOW past AS (
    PARTITION BY operation, admin_level, admin_code ORDER BY round
    ROWS BETWEEN getvariable('window') PRECEDING AND 1 PRECEDING
);

-- All methods are judged on the same rows: those where each of them has enough history.
CREATE TABLE backtest AS
WITH judged AS (
    SELECT operation, admin_level, round, idps, prev_idps, m.*
    FROM tolerances
    -- The expected figure is stated, not worked back from the error: logs treat 0 as 1, so
    -- working back would miss a fall to zero that the alert rule catches.
    CROSS JOIN LATERAL (VALUES
        ('last_value', log_change, wobble, prev_idps),
        (
            'last_value_sqrt', log_change,
            greatest(sqrt_wobble, getvariable('min_wobble')), prev_idps
        ),
        (
            'trend', trend_error, greatest(trend_wobble, getvariable('min_wobble')),
            greatest(idps, 1) / exp(trend_error)
        )
    ) AS m (method, error, tolerance, expected)
    WHERE past_errors >= getvariable('min_changes')
)
SELECT
    operation, admin_level, method,
    count(*) AS cases,
    median(abs(error)) AS median_error,
    avg(abs(error)) AS mean_error,
    avg(CAST(
        abs(error / tolerance) > getvariable('wobbles')
        AND abs(idps - expected) >= getvariable('min_people')
    AS INTEGER)) AS alert_rate
FROM judged
GROUP BY ALL
ORDER BY ALL;

-- Must be empty. Each row is a broken promise, and the build stops.
CREATE TABLE problems AS
SELECT DISTINCT 'unknown cause label, add it to gold.sql: ' || reason AS problem
FROM idp_reason
WHERE trim(split_part(reason, ';', 1)) NOT IN (
    'Conflict', 'Conflict/violence', 'Insecurity', 'Natural disaster', 'Other reason'
)
UNION ALL
SELECT 'rows lost between silver and gold'
WHERE (SELECT count(*) FROM features) <> (
    SELECT count(*) FROM idp ANTI JOIN unusable USING (operation, round, admin_level)
)
UNION ALL
SELECT concat_ws(' ', operation, 'round', round, admin_code)
    || ': dated the same as or before the previous round'
FROM changes
WHERE days_since_prev <= 0;
