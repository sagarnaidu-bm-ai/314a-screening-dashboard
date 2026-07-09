"""
Update all KYC Comparison Dashboard cards to pivoted format:
Each date = one row, arms as columns.
"""

import os
import requests

METABASE_HOST = os.environ["METABASE_HOST"]
METABASE_USERNAME = os.environ["METABASE_USERNAME"]
METABASE_PASSWORD = os.environ["METABASE_PASSWORD"]
DATABASE_ID = 2

TEMPLATE_TAGS = {
    "from": {
        "id": "from_date", "name": "from", "display-name": "From Date",
        "type": "date", "default": "2026-07-01", "required": True,
    },
    "to": {
        "id": "to_date", "name": "to", "display-name": "To Date",
        "type": "date", "default": "2026-07-09", "required": True,
    },
}


def get_session():
    resp = requests.post(f"{METABASE_HOST}/api/session",
        json={"username": METABASE_USERNAME, "password": METABASE_PASSWORD}, timeout=30)
    resp.raise_for_status()
    return resp.json()["id"]


def update_card(session, card_id, sql):
    resp = requests.put(f"{METABASE_HOST}/api/card/{card_id}",
        headers={"X-Metabase-Session": session},
        json={"dataset_query": {"database": DATABASE_ID, "type": "native",
              "native": {"query": sql, "template-tags": TEMPLATE_TAGS}}, "display": "table"},
        timeout=60)
    print(f"  {'✅' if resp.status_code == 200 else '❌'} Card {card_id}: {resp.status_code}")


# Helper CTE fragments
EXISTING_DATE = "date_trunc('day', created)"
UKS_DATE = "date_trunc('day', created_at)"
DATE_FILTER_EXISTING = """created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day"""
DATE_FILTER_UKS = """created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day"""

UPDATES = {

    # =========================================================================
    # F01 — Enrollments Assigned + SRM
    # =========================================================================
    8388: """
WITH existing AS (
    SELECT date_trunc('day', created) AS dt, COUNT(DISTINCT bright_uid) AS cnt
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE' AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_a AS (
    SELECT date_trunc('day', created_at) AS dt, COUNT(DISTINCT bright_uid) AS cnt
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a' AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_b AS (
    SELECT date_trunc('day', created_at) AS dt, COUNT(DISTINCT bright_uid) AS cnt
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b' AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
dates AS (
    SELECT dt FROM existing UNION SELECT dt FROM uks_a UNION SELECT dt FROM uks_b
)
SELECT
    d.dt AS report_date,
    COALESCE(e.cnt, 0) AS existing_enrollments,
    COALESCE(a.cnt, 0) AS uks_a_enrollments,
    COALESCE(b.cnt, 0) AS uks_b_enrollments,
    COALESCE(e.cnt, 0) + COALESCE(a.cnt, 0) + COALESCE(b.cnt, 0) AS total,
    CASE WHEN COALESCE(b.cnt, 0) > 0
         THEN ROUND(1.0 * COALESCE(a.cnt, 0) / b.cnt, 2)
         ELSE NULL
    END AS srm_ratio_a_to_b
FROM dates d
LEFT JOIN existing e ON d.dt = e.dt
LEFT JOIN uks_a a ON d.dt = a.dt
LEFT JOIN uks_b b ON d.dt = b.dt
ORDER BY d.dt
""",

    # =========================================================================
    # F02 — Overall Pass Rate %
    # =========================================================================
    8389: """
WITH existing AS (
    SELECT date_trunc('day', created) AS dt,
           COUNT(DISTINCT CASE WHEN status IN ('PASSED','FAILED') THEN bright_uid END) AS decided,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE' AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_a AS (
    SELECT date_trunc('day', created_at) AS dt,
           COUNT(DISTINCT CASE WHEN status IN ('PASSED','FAILED') THEN bright_uid END) AS decided,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a' AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_b AS (
    SELECT date_trunc('day', created_at) AS dt,
           COUNT(DISTINCT CASE WHEN status IN ('PASSED','FAILED') THEN bright_uid END) AS decided,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b' AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
dates AS (SELECT dt FROM existing UNION SELECT dt FROM uks_a UNION SELECT dt FROM uks_b)
SELECT
    d.dt AS report_date,
    COALESCE(e.decided, 0) AS existing_decided,
    ROUND(100.0 * e.passed / NULLIF(e.decided, 0), 2) AS existing_pass_rate,
    COALESCE(a.decided, 0) AS uks_a_decided,
    CASE WHEN COALESCE(a.decided, 0) >= 50 THEN ROUND(100.0 * a.passed / a.decided, 2) ELSE NULL END AS uks_a_pass_rate,
    COALESCE(b.decided, 0) AS uks_b_decided,
    CASE WHEN COALESCE(b.decided, 0) >= 50 THEN ROUND(100.0 * b.passed / b.decided, 2) ELSE NULL END AS uks_b_pass_rate
FROM dates d
LEFT JOIN existing e ON d.dt = e.dt
LEFT JOIN uks_a a ON d.dt = a.dt
LEFT JOIN uks_b b ON d.dt = b.dt
ORDER BY d.dt
""",

    # =========================================================================
    # F03 — Decided: Pass / Decline / In-progress
    # =========================================================================
    8390: """
WITH existing AS (
    SELECT date_trunc('day', created) AS dt,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed,
           COUNT(DISTINCT CASE WHEN status = 'FAILED' THEN bright_uid END) AS declined,
           COUNT(DISTINCT CASE WHEN status NOT IN ('PASSED','FAILED') THEN bright_uid END) AS in_progress
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE' AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_a AS (
    SELECT date_trunc('day', created_at) AS dt,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed,
           COUNT(DISTINCT CASE WHEN status = 'FAILED' THEN bright_uid END) AS declined,
           COUNT(DISTINCT CASE WHEN status IN ('PENDING','ERROR') THEN bright_uid END) AS in_progress
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a' AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_b AS (
    SELECT date_trunc('day', created_at) AS dt,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed,
           COUNT(DISTINCT CASE WHEN status = 'FAILED' THEN bright_uid END) AS declined,
           COUNT(DISTINCT CASE WHEN status IN ('PENDING','ERROR') THEN bright_uid END) AS in_progress
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b' AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
dates AS (SELECT dt FROM existing UNION SELECT dt FROM uks_a UNION SELECT dt FROM uks_b)
SELECT
    d.dt AS report_date,
    COALESCE(e.passed, 0) AS existing_passed,
    COALESCE(e.declined, 0) AS existing_declined,
    COALESCE(e.in_progress, 0) AS existing_in_progress,
    COALESCE(a.passed, 0) AS uks_a_passed,
    COALESCE(a.declined, 0) AS uks_a_declined,
    COALESCE(a.in_progress, 0) AS uks_a_in_progress,
    COALESCE(b.passed, 0) AS uks_b_passed,
    COALESCE(b.declined, 0) AS uks_b_declined,
    COALESCE(b.in_progress, 0) AS uks_b_in_progress
FROM dates d
LEFT JOIN existing e ON d.dt = e.dt
LEFT JOIN uks_a a ON d.dt = a.dt
LEFT JOIN uks_b b ON d.dt = b.dt
ORDER BY d.dt
""",

    # =========================================================================
    # F04 — KYC Initiated
    # =========================================================================
    8391: """
WITH existing AS (
    SELECT date_trunc('day', created) AS dt, COUNT(DISTINCT bright_uid) AS cnt
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE' AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_a AS (
    SELECT date_trunc('day', created_at) AS dt, COUNT(DISTINCT bright_uid) AS cnt
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a' AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_b AS (
    SELECT date_trunc('day', created_at) AS dt, COUNT(DISTINCT bright_uid) AS cnt
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b' AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
dates AS (SELECT dt FROM existing UNION SELECT dt FROM uks_a UNION SELECT dt FROM uks_b)
SELECT
    d.dt AS report_date,
    COALESCE(e.cnt, 0) AS existing_initiated,
    COALESCE(a.cnt, 0) AS uks_a_initiated,
    COALESCE(b.cnt, 0) AS uks_b_initiated
FROM dates d
LEFT JOIN existing e ON d.dt = e.dt
LEFT JOIN uks_a a ON d.dt = a.dt
LEFT JOIN uks_b b ON d.dt = b.dt
ORDER BY d.dt
""",

    # =========================================================================
    # F05 — Primary Provider Pass Rate %
    # =========================================================================
    8392: """
WITH existing AS (
    SELECT date_trunc('day', created) AS dt,
           COUNT(DISTINCT bright_uid) AS total,
           COUNT(DISTINCT CASE WHEN json_extract_scalar(idology_response, '$.response.summary-result.key') = 'id.success' THEN bright_uid END) AS passed
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE' AND idology_response IS NOT NULL
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_a AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT fl.bright_uid) AS total,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS passed
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a' AND fl.step_name = 'idology' AND fl.is_initial_step = true AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_b AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT fl.bright_uid) AS total,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS passed
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b' AND fl.step_name = 'lexisnexis' AND fl.is_initial_step = true AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
dates AS (SELECT dt FROM existing UNION SELECT dt FROM uks_a UNION SELECT dt FROM uks_b)
SELECT
    d.dt AS report_date,
    COALESCE(e.total, 0) AS existing_idology_total,
    ROUND(100.0 * e.passed / NULLIF(e.total, 0), 2) AS existing_idology_pass_rate,
    COALESCE(a.total, 0) AS uks_a_idology_total,
    ROUND(100.0 * a.passed / NULLIF(a.total, 0), 2) AS uks_a_idology_pass_rate,
    COALESCE(b.total, 0) AS uks_b_ln_total,
    ROUND(100.0 * b.passed / NULLIF(b.total, 0), 2) AS uks_b_ln_pass_rate
FROM dates d
LEFT JOIN existing e ON d.dt = e.dt
LEFT JOIN uks_a a ON d.dt = a.dt
LEFT JOIN uks_b b ON d.dt = b.dt
ORDER BY d.dt
""",

    # =========================================================================
    # F06 — Fallback Provider Pass Rate (SSN / Non-SSN)
    # =========================================================================
    8393: """
WITH uks_a_fb AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT fl.bright_uid) AS total,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS passed,
           COUNT(DISTINCT CASE WHEN fl.status = 'FAIL_SSN' THEN fl.bright_uid END) AS ssn_fail,
           COUNT(DISTINCT CASE WHEN fl.status = 'FAIL_NON_SSN' THEN fl.bright_uid END) AS non_ssn_fail,
           COUNT(DISTINCT CASE WHEN fl.status = 'FAIL_HARD_BLOCK' THEN fl.bright_uid END) AS hard_block
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a' AND fl.step_name = 'lexisnexis' AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_b_fb AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT fl.bright_uid) AS total,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS passed,
           COUNT(DISTINCT CASE WHEN fl.status IN ('FAIL_SSN','FAIL_SSN|FAIL_MOB') THEN fl.bright_uid END) AS ssn_fail,
           COUNT(DISTINCT CASE WHEN fl.status = 'FAIL' THEN fl.bright_uid END) AS non_ssn_fail
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b' AND fl.step_name = 'idology' AND fl.is_initial_step = false AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
dates AS (SELECT dt FROM uks_a_fb UNION SELECT dt FROM uks_b_fb)
SELECT
    d.dt AS report_date,
    COALESCE(a.total, 0) AS uks_a_ln_fallback_total,
    COALESCE(a.passed, 0) AS uks_a_ln_passed,
    COALESCE(a.ssn_fail, 0) AS uks_a_ln_ssn_fail,
    COALESCE(a.non_ssn_fail, 0) AS uks_a_ln_non_ssn_fail,
    COALESCE(a.hard_block, 0) AS uks_a_ln_hard_block,
    COALESCE(b.total, 0) AS uks_b_ido_fallback_total,
    COALESCE(b.passed, 0) AS uks_b_ido_passed,
    COALESCE(b.ssn_fail, 0) AS uks_b_ido_ssn_fail,
    COALESCE(b.non_ssn_fail, 0) AS uks_b_ido_non_ssn_fail
FROM dates d
LEFT JOIN uks_a_fb a ON d.dt = a.dt
LEFT JOIN uks_b_fb b ON d.dt = b.dt
ORDER BY d.dt
""",

    # =========================================================================
    # F08/F09 — Persona IDV
    # =========================================================================
    8394: """
WITH existing AS (
    SELECT date_trunc('day', created) AS dt,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL THEN bright_uid END) AS triggered,
           COUNT(DISTINCT CASE WHEN persona_response IS NOT NULL THEN bright_uid END) AS completed
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE' AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_a AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT fl.bright_uid) AS triggered,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS completed
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a' AND fl.step_name = 'persona_idv'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_b AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT fl.bright_uid) AS triggered,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS completed
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b' AND fl.step_name = 'persona_idv'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
dates AS (SELECT dt FROM existing UNION SELECT dt FROM uks_a UNION SELECT dt FROM uks_b)
SELECT
    d.dt AS report_date,
    COALESCE(e.triggered, 0) AS existing_persona_triggered,
    COALESCE(e.completed, 0) AS existing_persona_completed,
    ROUND(100.0 * e.completed / NULLIF(e.triggered, 0), 2) AS existing_completion_pct,
    COALESCE(a.triggered, 0) AS uks_a_persona_triggered,
    COALESCE(a.completed, 0) AS uks_a_persona_completed,
    ROUND(100.0 * a.completed / NULLIF(a.triggered, 0), 2) AS uks_a_completion_pct,
    COALESCE(b.triggered, 0) AS uks_b_persona_triggered,
    COALESCE(b.completed, 0) AS uks_b_persona_completed,
    ROUND(100.0 * b.completed / NULLIF(b.triggered, 0), 2) AS uks_b_completion_pct
FROM dates d
LEFT JOIN existing e ON d.dt = e.dt
LEFT JOIN uks_a a ON d.dt = a.dt
LEFT JOIN uks_b b ON d.dt = b.dt
ORDER BY d.dt
""",

    # =========================================================================
    # F10 — SSN Escalation
    # =========================================================================
    8395: """
WITH esc AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           us.flow_graph_name,
           COUNT(DISTINCT fl.bright_uid) AS triggered,
           COUNT(DISTINCT CASE WHEN fl.status = 'DIFFERENT_INPUT' THEN fl.bright_uid END) AS restarted,
           COUNT(DISTINCT CASE WHEN us.status = 'FAILED' AND fl.step_attempt >= 3 THEN fl.bright_uid END) AS declined,
           ARRAY_JOIN(ARRAY_AGG(DISTINCT fl.bright_uid), ', ') AS case_ids
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name IN ('dm_experiment_flow_a','dm_experiment_flow_b')
      AND fl.step_name = 'idology' AND fl.step_attempt > 1
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1, 2
)
SELECT
    dt AS report_date,
    COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_a' THEN triggered END), 0) AS uks_a_triggered,
    COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_a' THEN restarted END), 0) AS uks_a_restarted,
    COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_a' THEN declined END), 0) AS uks_a_declined,
    MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_a' THEN case_ids END) AS uks_a_case_ids,
    COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_b' THEN triggered END), 0) AS uks_b_triggered,
    COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_b' THEN restarted END), 0) AS uks_b_restarted,
    COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_b' THEN declined END), 0) AS uks_b_declined,
    MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_b' THEN case_ids END) AS uks_b_case_ids
FROM esc
GROUP BY dt
ORDER BY dt
""",

    # =========================================================================
    # F11 — E2E Time to Decision P50 / P95
    # =========================================================================
    8396: """
WITH existing AS (
    SELECT date_trunc('day', created) AS dt,
           APPROX_PERCENTILE(DATE_DIFF('second', created, decided_at), 0.50) AS p50,
           APPROX_PERCENTILE(DATE_DIFF('second', created, decided_at), 0.95) AS p95,
           COUNT(*) AS n
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE' AND status IN ('PASSED','FAILED') AND decided_at IS NOT NULL
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_a AS (
    SELECT date_trunc('day', created_at) AS dt,
           APPROX_PERCENTILE(DATE_DIFF('second', created_at, decided_at), 0.50) AS p50,
           APPROX_PERCENTILE(DATE_DIFF('second', created_at, decided_at), 0.95) AS p95,
           COUNT(*) AS n
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a' AND status IN ('PASSED','FAILED') AND decided_at IS NOT NULL
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_b AS (
    SELECT date_trunc('day', created_at) AS dt,
           APPROX_PERCENTILE(DATE_DIFF('second', created_at, decided_at), 0.50) AS p50,
           APPROX_PERCENTILE(DATE_DIFF('second', created_at, decided_at), 0.95) AS p95,
           COUNT(*) AS n
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b' AND status IN ('PASSED','FAILED') AND decided_at IS NOT NULL
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
dates AS (SELECT dt FROM existing UNION SELECT dt FROM uks_a UNION SELECT dt FROM uks_b)
SELECT
    d.dt AS report_date,
    e.p50 AS existing_p50s, e.p95 AS existing_p95s, COALESCE(e.n, 0) AS existing_n,
    a.p50 AS uks_a_p50s, a.p95 AS uks_a_p95s, COALESCE(a.n, 0) AS uks_a_n,
    b.p50 AS uks_b_p50s, b.p95 AS uks_b_p95s, COALESCE(b.n, 0) AS uks_b_n
FROM dates d
LEFT JOIN existing e ON d.dt = e.dt
LEFT JOIN uks_a a ON d.dt = a.dt
LEFT JOIN uks_b b ON d.dt = b.dt
ORDER BY d.dt
""",

    # =========================================================================
    # F12 — Hard Block Count (LN)
    # =========================================================================
    8397: """
WITH ln AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           us.flow_graph_name,
           COUNT(DISTINCT CASE WHEN fl.status = 'FAIL_HARD_BLOCK' THEN fl.bright_uid END) AS hard_blocks,
           COUNT(DISTINCT fl.bright_uid) AS total
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name IN ('dm_experiment_flow_a','dm_experiment_flow_b')
      AND fl.step_name = 'lexisnexis' AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1, 2
)
SELECT
    dt AS report_date,
    COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_a' THEN hard_blocks END), 0) AS uks_a_hard_blocks,
    COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_a' THEN total END), 0) AS uks_a_ln_total,
    ROUND(100.0 * MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_a' THEN hard_blocks END)
          / NULLIF(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_a' THEN total END), 0), 2) AS uks_a_hard_block_pct,
    COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_b' THEN hard_blocks END), 0) AS uks_b_hard_blocks,
    COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_b' THEN total END), 0) AS uks_b_ln_total,
    ROUND(100.0 * MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_b' THEN hard_blocks END)
          / NULLIF(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_b' THEN total END), 0), 2) AS uks_b_hard_block_pct
FROM ln
GROUP BY dt
ORDER BY dt
""",

    # =========================================================================
    # B01 — Cost per Pass
    # =========================================================================
    8398: """
WITH existing AS (
    SELECT date_trunc('day', created) AS dt,
           COUNT(DISTINCT CASE WHEN idology_response IS NOT NULL THEN bright_uid END) AS ido,
           COUNT(DISTINCT CASE WHEN lexisnexis_response IS NOT NULL THEN bright_uid END) AS ln,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL THEN bright_uid END) AS persona,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE' AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_a AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS ido,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS ln,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS persona,
           COUNT(DISTINCT CASE WHEN us.status = 'PASSED' THEN us.bright_uid END) AS passed
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_b AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS ido,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS ln,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS persona,
           COUNT(DISTINCT CASE WHEN us.status = 'PASSED' THEN us.bright_uid END) AS passed
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
dates AS (SELECT dt FROM existing UNION SELECT dt FROM uks_a UNION SELECT dt FROM uks_b)
SELECT
    d.dt AS report_date,
    ROUND((COALESCE(e.ido,0)*0.32 + COALESCE(e.ln,0)*0.50 + COALESCE(e.persona,0)*2.00) / NULLIF(e.passed, 0), 2) AS existing_cost_per_pass,
    ROUND((COALESCE(a.ido,0)*0.32 + COALESCE(a.ln,0)*0.50 + COALESCE(a.persona,0)*2.00) / NULLIF(a.passed, 0), 2) AS uks_a_cost_per_pass,
    ROUND((COALESCE(b.ido,0)*0.32 + COALESCE(b.ln,0)*0.50 + COALESCE(b.persona,0)*2.00) / NULLIF(b.passed, 0), 2) AS uks_b_cost_per_pass,
    COALESCE(e.passed, 0) AS existing_passed,
    COALESCE(a.passed, 0) AS uks_a_passed,
    COALESCE(b.passed, 0) AS uks_b_passed
FROM dates d
LEFT JOIN existing e ON d.dt = e.dt
LEFT JOIN uks_a a ON d.dt = a.dt
LEFT JOIN uks_b b ON d.dt = b.dt
ORDER BY d.dt
""",

    # =========================================================================
    # B02 — Provider Calls
    # =========================================================================
    8399: """
WITH existing AS (
    SELECT date_trunc('day', created) AS dt,
           COUNT(DISTINCT CASE WHEN idology_response IS NOT NULL THEN bright_uid END) AS ido,
           COUNT(DISTINCT CASE WHEN lexisnexis_response IS NOT NULL THEN bright_uid END) AS ln,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL THEN bright_uid END) AS persona
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE' AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_a AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS ido,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS ln,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS persona
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_b AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS ido,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS ln,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS persona
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
dates AS (SELECT dt FROM existing UNION SELECT dt FROM uks_a UNION SELECT dt FROM uks_b)
SELECT
    d.dt AS report_date,
    COALESCE(e.ido, 0) AS existing_idology,
    COALESCE(e.ln, 0) AS existing_lexisnexis,
    COALESCE(e.persona, 0) AS existing_persona,
    COALESCE(a.ido, 0) AS uks_a_idology,
    COALESCE(a.ln, 0) AS uks_a_lexisnexis,
    COALESCE(a.persona, 0) AS uks_a_persona,
    COALESCE(b.ido, 0) AS uks_b_idology,
    COALESCE(b.ln, 0) AS uks_b_lexisnexis,
    COALESCE(b.persona, 0) AS uks_b_persona
FROM dates d
LEFT JOIN existing e ON d.dt = e.dt
LEFT JOIN uks_a a ON d.dt = a.dt
LEFT JOIN uks_b b ON d.dt = b.dt
ORDER BY d.dt
""",

    # =========================================================================
    # B03 — PA Screens Run / PA Hits
    # =========================================================================
    8400: """
WITH existing AS (
    SELECT date_trunc('day', created) AS dt,
           COUNT(DISTINCT bright_uid) AS total,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE' AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_a AS (
    SELECT date_trunc('day', created_at) AS dt,
           COUNT(DISTINCT bright_uid) AS total,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_b AS (
    SELECT date_trunc('day', created_at) AS dt,
           COUNT(DISTINCT bright_uid) AS total,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
dates AS (SELECT dt FROM existing UNION SELECT dt FROM uks_a UNION SELECT dt FROM uks_b)
SELECT
    d.dt AS report_date,
    COALESCE(e.total, 0) AS existing_pa_screens,
    '100%' AS existing_pa_scope,
    COALESCE(a.passed, 0) AS uks_a_pa_screens,
    ROUND(100.0 * a.passed / NULLIF(a.total, 0), 2) AS uks_a_pa_scope_pct,
    COALESCE(b.passed, 0) AS uks_b_pa_screens,
    ROUND(100.0 * b.passed / NULLIF(b.total, 0), 2) AS uks_b_pa_scope_pct
FROM dates d
LEFT JOIN existing e ON d.dt = e.dt
LEFT JOIN uks_a a ON d.dt = a.dt
LEFT JOIN uks_b b ON d.dt = b.dt
ORDER BY d.dt
""",

    # =========================================================================
    # B06 — Post-pass Downstream Progression
    # =========================================================================
    8401: """
WITH existing AS (
    SELECT date_trunc('day', k.created) AS dt,
           COUNT(DISTINCT k.bright_uid) AS passed,
           COUNT(DISTINCT CASE WHEN e.first_enrolled_on IS NOT NULL THEN k.bright_uid END) AS enrolled
    FROM iceberg_db.unified_kyc__kyc_status__entity k
    LEFT JOIN iceberg_db.meta_cube__user_current_state e ON k.bright_uid = e.bright_uid
    WHERE k.source = 'BE' AND k.status = 'PASSED'
      AND k.created >= CAST({{from}} AS timestamp) AND k.created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_a AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT us.bright_uid) AS passed,
           COUNT(DISTINCT CASE WHEN e.first_enrolled_on IS NOT NULL THEN us.bright_uid END) AS enrolled
    FROM iceberg_db.uks__user_status__entity us
    LEFT JOIN iceberg_db.meta_cube__user_current_state e ON us.bright_uid = e.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a' AND us.status = 'PASSED'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_b AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT us.bright_uid) AS passed,
           COUNT(DISTINCT CASE WHEN e.first_enrolled_on IS NOT NULL THEN us.bright_uid END) AS enrolled
    FROM iceberg_db.uks__user_status__entity us
    LEFT JOIN iceberg_db.meta_cube__user_current_state e ON us.bright_uid = e.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b' AND us.status = 'PASSED'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
dates AS (SELECT dt FROM existing UNION SELECT dt FROM uks_a UNION SELECT dt FROM uks_b)
SELECT
    d.dt AS report_date,
    COALESCE(e.passed, 0) AS existing_passed,
    COALESCE(e.enrolled, 0) AS existing_enrolled,
    ROUND(100.0 * e.enrolled / NULLIF(e.passed, 0), 2) AS existing_progression_pct,
    COALESCE(a.passed, 0) AS uks_a_passed,
    COALESCE(a.enrolled, 0) AS uks_a_enrolled,
    ROUND(100.0 * a.enrolled / NULLIF(a.passed, 0), 2) AS uks_a_progression_pct,
    COALESCE(b.passed, 0) AS uks_b_passed,
    COALESCE(b.enrolled, 0) AS uks_b_enrolled,
    ROUND(100.0 * b.enrolled / NULLIF(b.passed, 0), 2) AS uks_b_progression_pct
FROM dates d
LEFT JOIN existing e ON d.dt = e.dt
LEFT JOIN uks_a a ON d.dt = a.dt
LEFT JOIN uks_b b ON d.dt = b.dt
ORDER BY d.dt
""",

    # =========================================================================
    # R01–R10 — Integrity Violations
    # =========================================================================
    8402: """
WITH violations AS (
    SELECT date_trunc('day', us.created_at) AS dt, us.flow_graph_name,
           'R01' AS code, 'LN fail w/o classification' AS descr,
           COUNT(*) AS cnt
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name IN ('dm_experiment_flow_a','dm_experiment_flow_b')
      AND fl.step_name = 'lexisnexis' AND fl.status LIKE 'FAIL%'
      AND fl.status NOT IN ('FAIL_SSN','FAIL_NON_SSN','FAIL_HARD_BLOCK')
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1, 2

    UNION ALL

    SELECT date_trunc('day', us.created_at), us.flow_graph_name,
           'R06', 'SSN esc > 3 retries',
           COUNT(DISTINCT fl.bright_uid)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name IN ('dm_experiment_flow_a','dm_experiment_flow_b')
      AND fl.step_name = 'idology' AND fl.step_attempt > 3
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1, 2

    UNION ALL

    SELECT date_trunc('day', created_at), flow_graph_name,
           'R10', 'PENDING/ERROR > 24h',
           COUNT(DISTINCT bright_uid)
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name IN ('dm_experiment_flow_a','dm_experiment_flow_b')
      AND status IN ('PENDING','ERROR') AND DATE_DIFF('hour', created_at, NOW()) > 24
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1, 2
)
SELECT
    dt AS report_date,
    code AS violation,
    descr AS description,
    COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_a' THEN cnt END), 0) AS uks_a_count,
    COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_b' THEN cnt END), 0) AS uks_b_count,
    CASE WHEN COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_a' THEN cnt END), 0)
            + COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_b' THEN cnt END), 0) > 0
         THEN 'RED' ELSE 'GREEN' END AS status
FROM violations
GROUP BY dt, code, descr
ORDER BY dt, code
""",
}


def main():
    print("=== Updating all cards to pivoted (arms as columns) format ===\n")
    session = get_session()
    print("Authenticated.\n")
    for card_id, sql in UPDATES.items():
        update_card(session, card_id, sql)
    print(f"\nDone! Dashboard: https://cosmos-metabase.brightmoney.co/dashboard/346")


if __name__ == "__main__":
    main()
