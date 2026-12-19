-- Silver: one row per survey series, round and area, with one measurement counted.
-- Input: table `bronze`, the newest stored version of every round at admin levels 0, 1 and 2.
-- The rules and their evidence are in docs/decision-log.md (2026-12-19).

CREATE TABLE cleaned AS
SELECT
    operation,
    roundNumber AS round,
    assessmentType AS assessment_type,
    CAST(reportingDate AS DATE) AS reporting_date,
    admin_level,
    -- Codes changed from NGA008 to NG008 in 2026; both mean the same area.
    regexp_replace(
        CASE admin_level WHEN 1 THEN admin1Pcode WHEN 2 THEN admin2Pcode ELSE admin0Pcode END,
        '^NGA(\d)', 'NG\1'
    ) AS admin_code,
    trim(CASE admin_level WHEN 1 THEN admin1Name WHEN 2 THEN admin2Name ELSE admin0Name END)
        AS admin_name,
    -- "Natural Disaster" and "Natural disaster" are one label. Labels that differ in wording
    -- (Conflict, Conflict/violence) are kept apart: merging them is a stage 3 decision.
    upper(left(trim(displacementReason), 1)) || lower(substr(trim(displacementReason), 2))
        AS reason,
    numPresentIdpInd AS idps,
    numberMales AS males,
    numberFemales AS females,
    -- In these rows the state is right and the local area is wrong, so they count for the
    -- state but not for the local area.
    admin_level = 2 AND left(admin2Pcode, -3) <> admin1Pcode AS wrong_area
FROM bronze;

-- BA and SA measure the same people and are never added. BA is counted where it exists,
-- SA otherwise; North-East round 21 is the one reviewed exception.
CREATE TABLE counted AS
SELECT
    operation,
    round,
    CASE
        WHEN operation = 'Lake Chad Basin Crisis' AND round = 21 THEN 'SA'
        WHEN bool_or(assessment_type = 'BA') THEN 'BA'
        ELSE 'SA'
    END AS assessment_type
FROM cleaned
GROUP BY operation, round;

-- If a spelling ever changes, every round gets the most recent one.
CREATE TABLE names AS
SELECT admin_level, admin_code, arg_max(admin_name, (reporting_date, admin_name)) AS admin_name
FROM cleaned
GROUP BY admin_level, admin_code;

-- Only SA carries the sex split, so it is used as a share, never as a count.
CREATE TABLE sex AS
SELECT
    operation, round, admin_level, admin_code,
    sum(females) / nullif(sum(females) + sum(males), 0) AS female_share
FROM cleaned
WHERE assessment_type = 'SA' AND NOT wrong_area
GROUP BY ALL;

CREATE TABLE idp_reason AS
SELECT
    c.operation, c.round, c.reporting_date, c.admin_level, c.admin_code, c.reason,
    CAST(sum(c.idps) AS BIGINT) AS idps
FROM cleaned AS c
JOIN counted USING (operation, round, assessment_type)
WHERE c.admin_level > 0 AND NOT c.wrong_area
GROUP BY ALL
ORDER BY ALL;

CREATE TABLE idp AS
WITH totals AS (
    SELECT
        c.operation, c.round, c.admin_level, c.admin_code, c.assessment_type, c.reporting_date,
        left(c.admin_code, 5) AS state_code,
        CAST(sum(c.idps) AS BIGINT) AS idps
    FROM cleaned AS c
    JOIN counted USING (operation, round, assessment_type)
    WHERE c.admin_level > 0 AND NOT c.wrong_area
    GROUP BY ALL
)
SELECT
    t.operation, t.round, t.reporting_date, t.admin_level, t.admin_code, n.admin_name,
    t.state_code, s.admin_name AS state_name, t.assessment_type, t.idps, sex.female_share
FROM totals AS t
JOIN names AS n USING (admin_level, admin_code)
LEFT JOIN names AS s ON s.admin_level = 1 AND s.admin_code = t.state_code
LEFT JOIN sex USING (operation, round, admin_level, admin_code)
ORDER BY t.operation, t.round, t.admin_level, t.admin_code;

-- Must be empty. Each row is a broken promise, and the build stops.
CREATE TABLE problems AS
SELECT 'more than one row for ' || concat_ws(' / ', operation, round, admin_code) AS problem
FROM idp
GROUP BY operation, round, admin_level, admin_code
HAVING count(*) > 1
UNION ALL
-- Compared with the national table, which plays no part in building the rows above.
SELECT concat_ws(' ', operation, 'round', round, 'admin', l.admin_level)
    || ': total differs from the national total'
FROM (
    SELECT operation, round, sum(idps) AS idps
    FROM cleaned JOIN counted USING (operation, round, assessment_type)
    WHERE admin_level = 0
    GROUP BY ALL
) AS national
CROSS JOIN (VALUES (1), (2)) AS l (admin_level)
LEFT JOIN (
    SELECT operation, round, admin_level, sum(idps) AS idps FROM idp GROUP BY ALL
) AS areas USING (operation, round, admin_level)
WHERE areas.idps IS DISTINCT FROM national.idps
UNION ALL
SELECT concat_ws(' ', operation, 'round', round, admin_code) || ': reasons do not add up'
FROM idp
LEFT JOIN (
    SELECT operation, round, admin_level, admin_code, sum(idps) AS idps
    FROM idp_reason GROUP BY ALL
) AS r USING (operation, round, admin_level, admin_code)
WHERE r.idps IS DISTINCT FROM idp.idps
UNION ALL
SELECT 'no state name for ' || admin_code FROM idp WHERE state_name IS NULL;
