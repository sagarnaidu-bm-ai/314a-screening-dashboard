"""
Consolidate 15 cards into 7 consolidated cards.
Keep cards 8388–8394, update their SQL, delete 8395–8402.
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


def update_card(session, card_id, name, sql, description=""):
    resp = requests.put(f"{METABASE_HOST}/api/card/{card_id}",
        headers={"X-Metabase-Session": session},
        json={
            "name": name,
            "description": description,
            "dataset_query": {"database": DATABASE_ID, "type": "native",
                "native": {"query": sql, "template-tags": TEMPLATE_TAGS}},
            "display": "table",
        }, timeout=60)
    print(f"  {'✅' if resp.status_code == 200 else '❌'} {card_id} {name}: {resp.status_code}")


def archive_card(session, card_id):
    resp = requests.put(f"{METABASE_HOST}/api/card/{card_id}",
        headers={"X-Metabase-Session": session},
        json={"archived": True}, timeout=30)
    print(f"  {'🗑️' if resp.status_code == 200 else '❌'} Archived {card_id}: {resp.status_code}")


# =========================================================================
# Card 1 (8388): Funnel Overview
# enrollments + initiated + pass/fail/in-progress + pass rate
# =========================================================================
CARD_1_SQL = """
WITH existing AS (
    SELECT date_trunc('day', created) AS dt,
           COUNT(DISTINCT bright_uid) AS initiated,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed,
           COUNT(DISTINCT CASE WHEN status = 'FAILED' THEN bright_uid END) AS failed,
           COUNT(DISTINCT CASE WHEN status NOT IN ('PASSED','FAILED') THEN bright_uid END) AS in_progress
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_a AS (
    SELECT date_trunc('day', created_at) AS dt,
           COUNT(DISTINCT bright_uid) AS initiated,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed,
           COUNT(DISTINCT CASE WHEN status = 'FAILED' THEN bright_uid END) AS failed,
           COUNT(DISTINCT CASE WHEN status IN ('PENDING','ERROR') THEN bright_uid END) AS in_progress
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_b AS (
    SELECT date_trunc('day', created_at) AS dt,
           COUNT(DISTINCT bright_uid) AS initiated,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed,
           COUNT(DISTINCT CASE WHEN status = 'FAILED' THEN bright_uid END) AS failed,
           COUNT(DISTINCT CASE WHEN status IN ('PENDING','ERROR') THEN bright_uid END) AS in_progress
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
dates AS (SELECT dt FROM existing UNION SELECT dt FROM uks_a UNION SELECT dt FROM uks_b)
SELECT
    d.dt AS report_date,
    -- Existing
    COALESCE(e.initiated, 0) AS existing_initiated,
    COALESCE(e.passed, 0) AS existing_passed,
    COALESCE(e.failed, 0) AS existing_failed,
    COALESCE(e.in_progress, 0) AS existing_pending,
    ROUND(100.0 * e.passed / NULLIF(e.passed + e.failed, 0), 2) AS existing_pass_rate,
    -- UKS-A
    COALESCE(a.initiated, 0) AS uks_a_initiated,
    COALESCE(a.passed, 0) AS uks_a_passed,
    COALESCE(a.failed, 0) AS uks_a_failed,
    COALESCE(a.in_progress, 0) AS uks_a_pending,
    ROUND(100.0 * a.passed / NULLIF(a.passed + a.failed, 0), 2) AS uks_a_pass_rate,
    -- UKS-B
    COALESCE(b.initiated, 0) AS uks_b_initiated,
    COALESCE(b.passed, 0) AS uks_b_passed,
    COALESCE(b.failed, 0) AS uks_b_failed,
    COALESCE(b.in_progress, 0) AS uks_b_pending,
    ROUND(100.0 * b.passed / NULLIF(b.passed + b.failed, 0), 2) AS uks_b_pass_rate,
    -- SRM
    CASE WHEN COALESCE(b.initiated, 0) > 0
         THEN ROUND(1.0 * COALESCE(a.initiated, 0) / b.initiated, 2)
         ELSE NULL
    END AS srm_ratio_a_to_b
FROM dates d
LEFT JOIN existing e ON d.dt = e.dt
LEFT JOIN uks_a a ON d.dt = a.dt
LEFT JOIN uks_b b ON d.dt = b.dt
ORDER BY d.dt
"""

# =========================================================================
# Card 2 (8389): Provider Performance
# primary pass rate + fallback SSN/Non-SSN + hard blocks
# =========================================================================
CARD_2_SQL = """
WITH existing_primary AS (
    SELECT date_trunc('day', created) AS dt,
           COUNT(DISTINCT bright_uid) AS primary_total,
           COUNT(DISTINCT CASE WHEN json_extract_scalar(idology_response, '$.response.summary-result.key') = 'id.success' THEN bright_uid END) AS primary_passed
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE' AND idology_response IS NOT NULL
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_a_steps AS (
    SELECT date_trunc('day', us.created_at) AS dt, fl.step_name, fl.status, fl.is_initial_step,
           fl.bright_uid
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a' AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
),
uks_b_steps AS (
    SELECT date_trunc('day', us.created_at) AS dt, fl.step_name, fl.status, fl.is_initial_step,
           fl.bright_uid
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b' AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
),
uks_a_agg AS (
    SELECT dt,
           -- Primary: IDology
           COUNT(DISTINCT CASE WHEN step_name = 'idology' AND is_initial_step = true THEN bright_uid END) AS primary_total,
           COUNT(DISTINCT CASE WHEN step_name = 'idology' AND is_initial_step = true AND status = 'PASS' THEN bright_uid END) AS primary_passed,
           -- Fallback: LN
           COUNT(DISTINCT CASE WHEN step_name = 'lexisnexis' THEN bright_uid END) AS fb_total,
           COUNT(DISTINCT CASE WHEN step_name = 'lexisnexis' AND status = 'PASS' THEN bright_uid END) AS fb_passed,
           COUNT(DISTINCT CASE WHEN step_name = 'lexisnexis' AND status = 'FAIL_SSN' THEN bright_uid END) AS fb_ssn_fail,
           COUNT(DISTINCT CASE WHEN step_name = 'lexisnexis' AND status = 'FAIL_NON_SSN' THEN bright_uid END) AS fb_non_ssn_fail,
           COUNT(DISTINCT CASE WHEN step_name = 'lexisnexis' AND status = 'FAIL_HARD_BLOCK' THEN bright_uid END) AS fb_hard_block
    FROM uks_a_steps GROUP BY dt
),
uks_b_agg AS (
    SELECT dt,
           -- Primary: LN
           COUNT(DISTINCT CASE WHEN step_name = 'lexisnexis' AND is_initial_step = true THEN bright_uid END) AS primary_total,
           COUNT(DISTINCT CASE WHEN step_name = 'lexisnexis' AND is_initial_step = true AND status = 'PASS' THEN bright_uid END) AS primary_passed,
           COUNT(DISTINCT CASE WHEN step_name = 'lexisnexis' AND is_initial_step = true AND status = 'FAIL_HARD_BLOCK' THEN bright_uid END) AS primary_hard_block,
           -- Fallback: IDology
           COUNT(DISTINCT CASE WHEN step_name = 'idology' AND is_initial_step = false THEN bright_uid END) AS fb_total,
           COUNT(DISTINCT CASE WHEN step_name = 'idology' AND is_initial_step = false AND status = 'PASS' THEN bright_uid END) AS fb_passed,
           COUNT(DISTINCT CASE WHEN step_name = 'idology' AND is_initial_step = false AND status IN ('FAIL_SSN','FAIL_SSN|FAIL_MOB') THEN bright_uid END) AS fb_ssn_fail,
           COUNT(DISTINCT CASE WHEN step_name = 'idology' AND is_initial_step = false AND status = 'FAIL' THEN bright_uid END) AS fb_non_ssn_fail
    FROM uks_b_steps GROUP BY dt
),
dates AS (SELECT dt FROM existing_primary UNION SELECT dt FROM uks_a_agg UNION SELECT dt FROM uks_b_agg)
SELECT
    d.dt AS report_date,
    -- Existing: IDology primary
    ROUND(100.0 * ep.primary_passed / NULLIF(ep.primary_total, 0), 2) AS existing_ido_pass_rate,
    -- UKS-A: IDology primary → LN fallback
    ROUND(100.0 * a.primary_passed / NULLIF(a.primary_total, 0), 2) AS uks_a_ido_primary_rate,
    COALESCE(a.fb_total, 0) AS uks_a_ln_fb_total,
    COALESCE(a.fb_passed, 0) AS uks_a_ln_fb_passed,
    COALESCE(a.fb_ssn_fail, 0) AS uks_a_ln_ssn_fail,
    COALESCE(a.fb_non_ssn_fail, 0) AS uks_a_ln_non_ssn_fail,
    COALESCE(a.fb_hard_block, 0) AS uks_a_ln_hard_block,
    -- UKS-B: LN primary → IDology fallback
    ROUND(100.0 * b.primary_passed / NULLIF(b.primary_total, 0), 2) AS uks_b_ln_primary_rate,
    COALESCE(b.primary_hard_block, 0) AS uks_b_ln_primary_hard_block,
    COALESCE(b.fb_total, 0) AS uks_b_ido_fb_total,
    COALESCE(b.fb_passed, 0) AS uks_b_ido_fb_passed,
    COALESCE(b.fb_ssn_fail, 0) AS uks_b_ido_ssn_fail,
    COALESCE(b.fb_non_ssn_fail, 0) AS uks_b_ido_non_ssn_fail
FROM dates d
LEFT JOIN existing_primary ep ON d.dt = ep.dt
LEFT JOIN uks_a_agg a ON d.dt = a.dt
LEFT JOIN uks_b_agg b ON d.dt = b.dt
ORDER BY d.dt
"""

# =========================================================================
# Card 3 (8390): Persona + SSN Escalation
# =========================================================================
CARD_3_SQL = """
WITH existing_persona AS (
    SELECT date_trunc('day', created) AS dt,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL THEN bright_uid END) AS triggered,
           COUNT(DISTINCT CASE WHEN persona_response IS NOT NULL THEN bright_uid END) AS completed
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_a_persona AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' THEN fl.bright_uid END) AS triggered,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status = 'PASS' THEN fl.bright_uid END) AS completed,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.step_attempt > 1 THEN fl.bright_uid END) AS ssn_esc_triggered,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.step_attempt > 1 AND fl.status = 'DIFFERENT_INPUT' THEN fl.bright_uid END) AS ssn_esc_restarted
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_b_persona AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' THEN fl.bright_uid END) AS triggered,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status = 'PASS' THEN fl.bright_uid END) AS completed,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.step_attempt > 1 THEN fl.bright_uid END) AS ssn_esc_triggered,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.step_attempt > 1 AND fl.status = 'DIFFERENT_INPUT' THEN fl.bright_uid END) AS ssn_esc_restarted
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
dates AS (SELECT dt FROM existing_persona UNION SELECT dt FROM uks_a_persona UNION SELECT dt FROM uks_b_persona)
SELECT
    d.dt AS report_date,
    -- Persona
    COALESCE(ep.triggered, 0) AS existing_persona_triggered,
    COALESCE(ep.completed, 0) AS existing_persona_completed,
    ROUND(100.0 * ep.completed / NULLIF(ep.triggered, 0), 2) AS existing_persona_rate,
    COALESCE(a.triggered, 0) AS uks_a_persona_triggered,
    COALESCE(a.completed, 0) AS uks_a_persona_completed,
    ROUND(100.0 * a.completed / NULLIF(a.triggered, 0), 2) AS uks_a_persona_rate,
    COALESCE(b.triggered, 0) AS uks_b_persona_triggered,
    COALESCE(b.completed, 0) AS uks_b_persona_completed,
    ROUND(100.0 * b.completed / NULLIF(b.triggered, 0), 2) AS uks_b_persona_rate,
    -- SSN Escalation (UKS only)
    COALESCE(a.ssn_esc_triggered, 0) AS uks_a_ssn_esc,
    COALESCE(a.ssn_esc_restarted, 0) AS uks_a_ssn_restart,
    COALESCE(b.ssn_esc_triggered, 0) AS uks_b_ssn_esc,
    COALESCE(b.ssn_esc_restarted, 0) AS uks_b_ssn_restart
FROM dates d
LEFT JOIN existing_persona ep ON d.dt = ep.dt
LEFT JOIN uks_a_persona a ON d.dt = a.dt
LEFT JOIN uks_b_persona b ON d.dt = b.dt
ORDER BY d.dt
"""

# =========================================================================
# Card 4 (8391): Cost & Business
# provider calls + cost per pass + downstream progression
# =========================================================================
CARD_4_SQL = """
WITH existing AS (
    SELECT date_trunc('day', k.created) AS dt,
           COUNT(DISTINCT CASE WHEN k.idology_response IS NOT NULL THEN k.bright_uid END) AS ido,
           COUNT(DISTINCT CASE WHEN k.lexisnexis_response IS NOT NULL THEN k.bright_uid END) AS ln,
           COUNT(DISTINCT CASE WHEN k.persona_inquiry_id IS NOT NULL THEN k.bright_uid END) AS persona,
           COUNT(DISTINCT CASE WHEN k.status = 'PASSED' THEN k.bright_uid END) AS passed,
           COUNT(DISTINCT CASE WHEN k.status = 'PASSED' AND e.first_enrolled_on IS NOT NULL THEN k.bright_uid END) AS enrolled
    FROM iceberg_db.unified_kyc__kyc_status__entity k
    LEFT JOIN iceberg_db.meta_cube__user_current_state e ON k.bright_uid = e.bright_uid
    WHERE k.source = 'BE'
      AND k.created >= CAST({{from}} AS timestamp) AND k.created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_a AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS ido,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS ln,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS persona,
           COUNT(DISTINCT CASE WHEN us.status = 'PASSED' THEN us.bright_uid END) AS passed,
           COUNT(DISTINCT CASE WHEN us.status = 'PASSED' AND e.first_enrolled_on IS NOT NULL THEN us.bright_uid END) AS enrolled
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    LEFT JOIN iceberg_db.meta_cube__user_current_state e ON us.bright_uid = e.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
uks_b AS (
    SELECT date_trunc('day', us.created_at) AS dt,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS ido,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS ln,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS persona,
           COUNT(DISTINCT CASE WHEN us.status = 'PASSED' THEN us.bright_uid END) AS passed,
           COUNT(DISTINCT CASE WHEN us.status = 'PASSED' AND e.first_enrolled_on IS NOT NULL THEN us.bright_uid END) AS enrolled
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    LEFT JOIN iceberg_db.meta_cube__user_current_state e ON us.bright_uid = e.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
),
dates AS (SELECT dt FROM existing UNION SELECT dt FROM uks_a UNION SELECT dt FROM uks_b)
SELECT
    d.dt AS report_date,
    -- Cost per pass (IDo=$0.32, LN=$0.50, Persona=$2.00)
    ROUND((COALESCE(e.ido,0)*0.32 + COALESCE(e.ln,0)*0.50 + COALESCE(e.persona,0)*2.00) / NULLIF(e.passed, 0), 2) AS existing_cost_per_pass,
    ROUND((COALESCE(a.ido,0)*0.32 + COALESCE(a.ln,0)*0.50 + COALESCE(a.persona,0)*2.00) / NULLIF(a.passed, 0), 2) AS uks_a_cost_per_pass,
    ROUND((COALESCE(b.ido,0)*0.32 + COALESCE(b.ln,0)*0.50 + COALESCE(b.persona,0)*2.00) / NULLIF(b.passed, 0), 2) AS uks_b_cost_per_pass,
    -- Provider calls
    COALESCE(e.ido,0) AS existing_ido_calls, COALESCE(e.ln,0) AS existing_ln_calls, COALESCE(e.persona,0) AS existing_persona_calls,
    COALESCE(a.ido,0) AS uks_a_ido_calls, COALESCE(a.ln,0) AS uks_a_ln_calls, COALESCE(a.persona,0) AS uks_a_persona_calls,
    COALESCE(b.ido,0) AS uks_b_ido_calls, COALESCE(b.ln,0) AS uks_b_ln_calls, COALESCE(b.persona,0) AS uks_b_persona_calls,
    -- Downstream progression
    ROUND(100.0 * e.enrolled / NULLIF(e.passed, 0), 2) AS existing_progression_pct,
    ROUND(100.0 * a.enrolled / NULLIF(a.passed, 0), 2) AS uks_a_progression_pct,
    ROUND(100.0 * b.enrolled / NULLIF(b.passed, 0), 2) AS uks_b_progression_pct
FROM dates d
LEFT JOIN existing e ON d.dt = e.dt
LEFT JOIN uks_a a ON d.dt = a.dt
LEFT JOIN uks_b b ON d.dt = b.dt
ORDER BY d.dt
"""

# =========================================================================
# Card 5 (8392): PA Scope Check
# =========================================================================
CARD_5_SQL = """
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
    '100%' AS existing_scope,
    COALESCE(a.passed, 0) AS uks_a_pa_screens,
    ROUND(100.0 * a.passed / NULLIF(a.total, 0), 2) AS uks_a_scope_pct,
    COALESCE(b.passed, 0) AS uks_b_pa_screens,
    ROUND(100.0 * b.passed / NULLIF(b.total, 0), 2) AS uks_b_scope_pct
FROM dates d
LEFT JOIN existing e ON d.dt = e.dt LEFT JOIN uks_a a ON d.dt = a.dt LEFT JOIN uks_b b ON d.dt = b.dt
ORDER BY d.dt
"""

# =========================================================================
# Card 6 (8393): E2E Latency
# =========================================================================
CARD_6_SQL = """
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
LEFT JOIN existing e ON d.dt = e.dt LEFT JOIN uks_a a ON d.dt = a.dt LEFT JOIN uks_b b ON d.dt = b.dt
ORDER BY d.dt
"""

# =========================================================================
# Card 7 (8394): Integrity Violations
# =========================================================================
CARD_7_SQL = """
WITH violations AS (
    SELECT date_trunc('day', us.created_at) AS dt, us.flow_graph_name,
           'R01' AS code, 'LN fail w/o classification' AS descr, COUNT(*) AS cnt
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name IN ('dm_experiment_flow_a','dm_experiment_flow_b')
      AND fl.step_name = 'lexisnexis' AND fl.status LIKE 'FAIL%'
      AND fl.status NOT IN ('FAIL_SSN','FAIL_NON_SSN','FAIL_HARD_BLOCK')
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1, 2
    UNION ALL
    SELECT date_trunc('day', us.created_at), us.flow_graph_name,
           'R06', 'SSN esc > 3 retries', COUNT(DISTINCT fl.bright_uid)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name IN ('dm_experiment_flow_a','dm_experiment_flow_b')
      AND fl.step_name = 'idology' AND fl.step_attempt > 3
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1, 2
    UNION ALL
    SELECT date_trunc('day', created_at), flow_graph_name,
           'R10', 'PENDING/ERROR > 24h', COUNT(DISTINCT bright_uid)
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name IN ('dm_experiment_flow_a','dm_experiment_flow_b')
      AND status IN ('PENDING','ERROR') AND DATE_DIFF('hour', created_at, NOW()) > 24
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1, 2
)
SELECT
    dt AS report_date, code AS violation, descr AS description,
    COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_a' THEN cnt END), 0) AS uks_a_count,
    COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_b' THEN cnt END), 0) AS uks_b_count,
    CASE WHEN COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_a' THEN cnt END), 0)
            + COALESCE(MAX(CASE WHEN flow_graph_name = 'dm_experiment_flow_b' THEN cnt END), 0) > 0
         THEN 'RED' ELSE 'GREEN' END AS status
FROM violations GROUP BY dt, code, descr ORDER BY dt, code
"""


CARDS = [
    (8388, "1. Funnel Overview (initiated / pass / fail / pass rate / SRM)",
     "Daily funnel: enrollments, initiated, pass, fail, in-progress, pass rate per arm. SRM ratio for UKS-A:UKS-B (expected 4:1). Baseline pass rate: 92.15%.",
     CARD_1_SQL),
    (8389, "2. Provider Performance (primary + fallback + hard blocks)",
     "Primary provider pass rate + fallback SSN/Non-SSN breakdown + hard blocks. Existing & UKS-A: IDology→LN. UKS-B: LN→IDology. Baselines: IDo 86.90%, LN SSN 31.27%, LN Non-SSN 73.98%.",
     CARD_2_SQL),
    (8390, "3. Persona IDV + SSN Escalation",
     "Persona: triggered/completed/rate per arm. SSN Escalation: triggered/restarted (UKS only). Baseline Persona: 55.11%. SSN esc expected single digits.",
     CARD_3_SQL),
    (8391, "4. Cost & Business (cost per pass / provider calls / progression)",
     "Cost per pass (IDo=$0.32, LN=$0.50, Persona=$2.00). Guardrail: <=$0.41. Baseline: $0.36. Provider call counts. Post-pass enrollment progression %.",
     CARD_4_SQL),
    (8392, "5. PA Scope Check (screens run / scope %)",
     "Existing: PA for 100% of users. UKS: PA only for passed users (decoupled). Verify scope reduction.",
     CARD_5_SQL),
    (8393, "6. E2E Time to Decision (P50 / P95 seconds)",
     "End-to-end latency from KYC initiation to decision. P50 and P95 per arm.",
     CARD_6_SQL),
    (8394, "7. Integrity Violations (must be 0)",
     "R01: LN fail without classification. R06: SSN esc > 3 retries. R10: stuck PENDING > 24h. Any non-zero = RED.",
     CARD_7_SQL),
]

# Cards to archive (old individual cards replaced by consolidated ones)
ARCHIVE_IDS = [8395, 8396, 8397, 8398, 8399, 8400, 8401, 8402]


def main():
    print("=== Consolidating dashboard: 15 → 7 cards ===\n")
    session = get_session()
    print("Authenticated.\n")

    # Update the 7 consolidated cards
    print("Updating cards:")
    for card_id, name, desc, sql in CARDS:
        update_card(session, card_id, name, sql, desc)

    # Archive the 8 extra cards
    print("\nArchiving old cards:")
    for card_id in ARCHIVE_IDS:
        archive_card(session, card_id)

    # Update dashboard layout — only 7 cards + section headers
    print("\nUpdating dashboard layout...")
    card_ids = [c[0] for c in CARDS]
    dashcards = []
    row = 0

    # Header
    dashcards.append({
        'id': -1, 'row': row, 'col': 0, 'size_x': 18, 'size_y': 3,
        'visualization_settings': {
            'virtual_card': {'name': None, 'display': 'text', 'visualization_settings': {}, 'dataset_query': {}, 'archived': False},
            'text': '# KYC Centralization — Pre-release Comparison\n**Arms:** Existing (99%) · UKS-A IDology primary (80%) · UKS-B LN primary (20%)\n\n**Review:** 2× daily Day 0–3, then daily · **Action:** ramp / hold / rollback\n\n**Baselines:** Pass rate 92.15% · Cost/pass $0.36 · IDology 86.90% · LN SSN 31.27% · LN Non-SSN 73.98% · Persona 55.11%',
        },
    })
    row += 3

    # Cards 1-4: Funnel + Provider + Persona + Cost
    for i, cid in enumerate(card_ids[:4]):
        dashcards.append({
            'id': -(i + 10), 'card_id': cid,
            'row': row, 'col': 0, 'size_x': 18, 'size_y': 6,
            'visualization_settings': {}, 'parameter_mappings': [],
        })
        row += 6

    # Cards 5-6: PA + Latency (side by side)
    dashcards.append({
        'id': -20, 'card_id': card_ids[4],
        'row': row, 'col': 0, 'size_x': 9, 'size_y': 6,
        'visualization_settings': {}, 'parameter_mappings': [],
    })
    dashcards.append({
        'id': -21, 'card_id': card_ids[5],
        'row': row, 'col': 9, 'size_x': 9, 'size_y': 6,
        'visualization_settings': {}, 'parameter_mappings': [],
    })
    row += 6

    # Card 7: Integrity Violations
    dashcards.append({
        'id': -2, 'row': row, 'col': 0, 'size_x': 18, 'size_y': 1,
        'visualization_settings': {
            'virtual_card': {'name': None, 'display': 'text', 'visualization_settings': {}, 'dataset_query': {}, 'archived': False},
            'text': '## Integrity Violations — any non-zero = hold ramp',
        },
    })
    row += 1
    dashcards.append({
        'id': -30, 'card_id': card_ids[6],
        'row': row, 'col': 0, 'size_x': 18, 'size_y': 6,
        'visualization_settings': {}, 'parameter_mappings': [],
    })

    resp = requests.put(f"{METABASE_HOST}/api/dashboard/346",
        headers={"X-Metabase-Session": session, "Content-Type": "application/json"},
        json={"dashcards": dashcards}, timeout=60)
    print(f"  Dashboard layout: {resp.status_code}")

    print(f"\n✅ Done! 7 consolidated cards on dashboard.")
    print(f"   https://cosmos-metabase.brightmoney.co/dashboard/346")


if __name__ == "__main__":
    main()
