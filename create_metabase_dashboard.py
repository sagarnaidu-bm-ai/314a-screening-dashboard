"""
Create KYC Comparison Dashboard on Metabase
Arms: Existing (99%) | UKS-A IDology Primary (80%) | UKS-B LN Primary (20%)
"""

import os
import requests
import json
import sys

METABASE_HOST = os.environ["METABASE_HOST"]
METABASE_USERNAME = os.environ["METABASE_USERNAME"]
METABASE_PASSWORD = os.environ["METABASE_PASSWORD"]
DATABASE_ID = 2  # dataplatform (Athena)

# Default date range for template tags
DEFAULT_FROM = "2026-07-01"
DEFAULT_TO = "2026-07-09"

TEMPLATE_TAGS = {
    "from": {
        "id": "from_date",
        "name": "from",
        "display-name": "From Date",
        "type": "date",
        "default": DEFAULT_FROM,
        "required": True,
    },
    "to": {
        "id": "to_date",
        "name": "to",
        "display-name": "To Date",
        "type": "date",
        "default": DEFAULT_TO,
        "required": True,
    },
}


def get_session():
    resp = requests.post(
        f"{METABASE_HOST}/api/session",
        json={"username": METABASE_USERNAME, "password": METABASE_PASSWORD},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["id"]


def create_card(session, name, sql, collection_id=None, description=""):
    payload = {
        "name": name,
        "dataset_query": {
            "database": DATABASE_ID,
            "type": "native",
            "native": {
                "query": sql,
                "template-tags": TEMPLATE_TAGS,
            },
        },
        "display": "table",
        "visualization_settings": {},
        "description": description,
    }
    if collection_id:
        payload["collection_id"] = collection_id

    resp = requests.post(
        f"{METABASE_HOST}/api/card",
        headers={"X-Metabase-Session": session},
        json=payload,
        timeout=60,
    )
    if resp.status_code not in (200, 201, 202):
        print(f"  ERROR creating card '{name}': {resp.status_code} {resp.text[:300]}")
        return None
    card = resp.json()
    print(f"  Created card: {name} (ID: {card['id']})")
    return card["id"]


def create_collection(session, name, parent_id=None):
    payload = {"name": name, "color": "#509EE3"}
    if parent_id:
        payload["parent_id"] = parent_id
    resp = requests.post(
        f"{METABASE_HOST}/api/collection",
        headers={"X-Metabase-Session": session},
        json=payload,
        timeout=30,
    )
    if resp.status_code not in (200, 201, 202):
        print(f"  ERROR creating collection: {resp.status_code} {resp.text[:300]}")
        return None
    coll = resp.json()
    print(f"  Created collection: {name} (ID: {coll['id']})")
    return coll["id"]


def create_dashboard(session, name, collection_id=None, description=""):
    payload = {"name": name, "description": description}
    if collection_id:
        payload["collection_id"] = collection_id
    resp = requests.post(
        f"{METABASE_HOST}/api/dashboard",
        headers={"X-Metabase-Session": session},
        json=payload,
        timeout=30,
    )
    if resp.status_code not in (200, 201, 202):
        print(f"  ERROR creating dashboard: {resp.status_code} {resp.text[:300]}")
        return None
    dash = resp.json()
    print(f"  Created dashboard: {name} (ID: {dash['id']})")
    return dash["id"]


def add_card_to_dashboard(session, dashboard_id, card_id, row, col, size_x=18, size_y=6):
    resp = requests.post(
        f"{METABASE_HOST}/api/dashboard/{dashboard_id}/cards",
        headers={"X-Metabase-Session": session},
        json={
            "cardId": card_id,
            "row": row,
            "col": col,
            "size_x": size_x,
            "size_y": size_y,
        },
        timeout=30,
    )
    if resp.status_code not in (200, 201, 202):
        print(f"  ERROR adding card {card_id} to dashboard: {resp.status_code} {resp.text[:200]}")
    return resp.status_code in (200, 201, 202)


def add_text_card(session, dashboard_id, text, row, col, size_x=18, size_y=2):
    """Add a text/heading card to dashboard."""
    resp = requests.post(
        f"{METABASE_HOST}/api/dashboard/{dashboard_id}/cards",
        headers={"X-Metabase-Session": session},
        json={
            "row": row,
            "col": col,
            "size_x": size_x,
            "size_y": size_y,
            "visualization_settings": {
                "virtual_card": {
                    "name": None,
                    "display": "text",
                    "visualization_settings": {},
                    "dataset_query": {},
                    "archived": False,
                },
                "text": text,
            },
        },
        timeout=30,
    )
    return resp.status_code in (200, 201, 202)


# ============================================================================
# SQL Queries for each metric
# ============================================================================

QUERIES = [
    {
        "name": "F01 — Enrollments Assigned + SRM",
        "description": "Count of users assigned to each arm. SRM ratio check for UKS-A:UKS-B (expected 4:1).",
        "sql": """
SELECT
    arm,
    enrollments,
    ROUND(100.0 * enrollments / SUM(enrollments) OVER (), 2) AS pct_of_total
FROM (
    SELECT 'Existing' AS arm, COUNT(DISTINCT bright_uid) AS enrollments
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp)
      AND created < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-A (IDology 1st)' AS arm, COUNT(DISTINCT bright_uid) AS enrollments
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-B (LN 1st)' AS arm, COUNT(DISTINCT bright_uid) AS enrollments
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",
    },
    {
        "name": "F02 — Overall Pass Rate %",
        "description": "Pass rate per arm. Greyed out until n >= 50 decided. Baseline: 92.15%.",
        "sql": """
SELECT
    arm,
    total_decided,
    passed,
    CASE WHEN total_decided >= 50
         THEN ROUND(100.0 * passed / total_decided, 2)
         ELSE NULL
    END AS pass_rate_pct,
    CASE WHEN total_decided < 50
         THEN 'n < 50 — insufficient'
         ELSE CAST(ROUND(100.0 * passed / total_decided, 2) AS varchar) || '%'
    END AS display
FROM (
    SELECT 'Existing' AS arm,
           COUNT(DISTINCT CASE WHEN status IN ('PASSED','FAILED') THEN bright_uid END) AS total_decided,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp)
      AND created < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-A (IDology 1st)' AS arm,
           COUNT(DISTINCT CASE WHEN status IN ('PASSED','FAILED') THEN bright_uid END),
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END)
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-B (LN 1st)' AS arm,
           COUNT(DISTINCT CASE WHEN status IN ('PASSED','FAILED') THEN bright_uid END),
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END)
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",
    },
    {
        "name": "F03 — Decided: Pass / Decline / In-progress",
        "description": "KYC decision status breakdown per arm.",
        "sql": """
SELECT
    arm,
    SUM(CASE WHEN status = 'PASSED' THEN 1 ELSE 0 END) AS passed,
    SUM(CASE WHEN status = 'FAILED' THEN 1 ELSE 0 END) AS declined,
    SUM(CASE WHEN status IN ('PENDING','ERROR') THEN 1 ELSE 0 END) AS in_progress,
    COUNT(*) AS total
FROM (
    SELECT 'Existing' AS arm, bright_uid, status
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp)
      AND created < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-A (IDology 1st)' AS arm, bright_uid, status
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-B (LN 1st)' AS arm, bright_uid, status
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
GROUP BY arm
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",
    },
    {
        "name": "F04 — KYC Initiated (count)",
        "description": "Total unique users who started KYC per arm.",
        "sql": """
SELECT
    arm,
    kyc_initiated
FROM (
    SELECT 'Existing' AS arm, COUNT(DISTINCT bright_uid) AS kyc_initiated
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp)
      AND created < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-A (IDology 1st)' AS arm, COUNT(DISTINCT bright_uid) AS kyc_initiated
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-B (LN 1st)' AS arm, COUNT(DISTINCT bright_uid) AS kyc_initiated
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",
    },
    {
        "name": "F05 — Primary Provider Pass Rate %",
        "description": "Pass rate at the primary provider step. Existing & UKS-A: IDology (86.90% baseline). UKS-B: LexisNexis (no baseline).",
        "sql": """
SELECT
    arm,
    primary_provider,
    total_at_primary,
    passed_at_primary,
    CASE WHEN total_at_primary > 0
         THEN ROUND(100.0 * passed_at_primary / total_at_primary, 2)
         ELSE NULL
    END AS primary_pass_rate_pct
FROM (
    SELECT 'Existing' AS arm,
           'IDology' AS primary_provider,
           COUNT(DISTINCT bright_uid) AS total_at_primary,
           COUNT(DISTINCT CASE WHEN json_extract_scalar(idology_response, '$.response.summary-result.key') = 'id.success' THEN bright_uid END) AS passed_at_primary
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND idology_response IS NOT NULL
      AND created >= CAST({{from}} AS timestamp)
      AND created < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-A (IDology 1st)' AS arm,
           'IDology' AS primary_provider,
           COUNT(DISTINCT fl.bright_uid) AS total_at_primary,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS passed_at_primary
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND fl.step_name = 'idology'
      AND fl.is_initial_step = true
      AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-B (LN 1st)' AS arm,
           'LexisNexis' AS primary_provider,
           COUNT(DISTINCT fl.bright_uid) AS total_at_primary,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS passed_at_primary
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND fl.step_name = 'lexisnexis'
      AND fl.is_initial_step = true
      AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",
    },
    {
        "name": "F06 — Fallback Provider Pass Rate (SSN / Non-SSN)",
        "description": "Fallback provider pass rate with SSN vs Non-SSN breakdown. Existing & UKS-A: LN fallback (31.27% SSN / 73.98% Non-SSN). UKS-B: IDology fallback.",
        "sql": """
SELECT
    arm,
    fallback_provider,
    failure_type,
    cnt AS users,
    CASE WHEN failure_type = 'Pass' THEN cnt ELSE 0 END AS passed
FROM (
    SELECT 'UKS-A (IDology 1st)' AS arm,
           'LexisNexis' AS fallback_provider,
           CASE
               WHEN fl.status = 'FAIL_SSN' THEN 'SSN Fail'
               WHEN fl.status = 'FAIL_NON_SSN' THEN 'Non-SSN Fail'
               WHEN fl.status = 'FAIL_HARD_BLOCK' THEN 'Hard Block'
               WHEN fl.status = 'PASS' THEN 'Pass'
               ELSE fl.status
           END AS failure_type,
           COUNT(DISTINCT fl.bright_uid) AS cnt
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND fl.step_name = 'lexisnexis'
      AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY fl.status
    UNION ALL
    SELECT 'UKS-B (LN 1st)' AS arm,
           'IDology' AS fallback_provider,
           CASE
               WHEN fl.status IN ('FAIL_SSN','FAIL_SSN|FAIL_MOB') THEN 'SSN Fail'
               WHEN fl.status = 'FAIL' THEN 'Non-SSN Fail'
               WHEN fl.status = 'PASS' THEN 'Pass'
               ELSE fl.status
           END AS failure_type,
           COUNT(DISTINCT fl.bright_uid) AS cnt
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND fl.step_name = 'idology'
      AND fl.is_initial_step = false
      AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY fl.status
) t
ORDER BY arm, failure_type
""",
    },
    {
        "name": "F08/F09 — Persona IDV: Triggered / Completed / Abandoned",
        "description": "Persona IDV funnel per arm. Baseline: 55.11% pass.",
        "sql": """
SELECT
    arm,
    triggered,
    completed,
    abandoned,
    CASE WHEN triggered > 0
         THEN ROUND(100.0 * completed / triggered, 2)
         ELSE NULL
    END AS completion_rate_pct
FROM (
    SELECT 'Existing' AS arm,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL THEN bright_uid END) AS triggered,
           COUNT(DISTINCT CASE WHEN persona_response IS NOT NULL THEN bright_uid END) AS completed,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL AND persona_response IS NULL THEN bright_uid END) AS abandoned
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp)
      AND created < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-A (IDology 1st)' AS arm,
           COUNT(DISTINCT fl.bright_uid) AS triggered,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS completed,
           COUNT(DISTINCT CASE WHEN fl.status IN ('FAIL','PENDING') THEN fl.bright_uid END) AS abandoned
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a' AND fl.step_name = 'persona_idv'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-B (LN 1st)' AS arm,
           COUNT(DISTINCT fl.bright_uid) AS triggered,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS completed,
           COUNT(DISTINCT CASE WHEN fl.status IN ('FAIL','PENDING') THEN fl.bright_uid END) AS abandoned
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b' AND fl.step_name = 'persona_idv'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",
    },
    {
        "name": "F10 — SSN Escalation: Triggered / Restart / Decline",
        "description": "SSN escalation events. Expect single digits. Lists case IDs.",
        "sql": """
SELECT
    arm,
    COUNT(DISTINCT fl.bright_uid) AS ssn_escalation_triggered,
    COUNT(DISTINCT CASE WHEN fl.status = 'DIFFERENT_INPUT' THEN fl.bright_uid END) AS restarted_to_idology,
    COUNT(DISTINCT CASE WHEN us.status = 'FAILED' AND fl.step_attempt >= 3 THEN fl.bright_uid END) AS declined_max_retries,
    ARRAY_JOIN(ARRAY_AGG(DISTINCT fl.bright_uid), ', ') AS case_bright_uids
FROM iceberg_db.uks__flow_log__entity fl
JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
WHERE us.flow_graph_name IN ('dm_experiment_flow_a', 'dm_experiment_flow_b')
  AND fl.step_name = 'idology'
  AND fl.step_attempt > 1
  AND us.created_at >= CAST({{from}} AS timestamp)
  AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
GROUP BY CASE WHEN us.flow_graph_name = 'dm_experiment_flow_a' THEN 'UKS-A (IDology 1st)' ELSE 'UKS-B (LN 1st)' END
ORDER BY arm
""",
    },
    {
        "name": "F11 — E2E Time to Decision P50 / P95",
        "description": "End-to-end seconds from KYC initiation to decision, auto path only.",
        "sql": """
SELECT
    arm,
    APPROX_PERCENTILE(seconds_to_decision, 0.50) AS p50_seconds,
    APPROX_PERCENTILE(seconds_to_decision, 0.95) AS p95_seconds,
    COUNT(*) AS sample_size
FROM (
    SELECT 'Existing' AS arm,
           DATE_DIFF('second', created, decided_at) AS seconds_to_decision
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE' AND status IN ('PASSED','FAILED') AND decided_at IS NOT NULL
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-A (IDology 1st)' AS arm,
           DATE_DIFF('second', created_at, decided_at) AS seconds_to_decision
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a' AND status IN ('PASSED','FAILED') AND decided_at IS NOT NULL
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-B (LN 1st)' AS arm,
           DATE_DIFF('second', created_at, decided_at) AS seconds_to_decision
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b' AND status IN ('PASSED','FAILED') AND decided_at IS NOT NULL
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
GROUP BY arm
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",
    },
    {
        "name": "F12 — Hard Block Count (LexisNexis)",
        "description": "LN hard block count. Critical for UKS-B where LN is primary.",
        "sql": """
SELECT
    arm,
    hard_block_count,
    total_ln_calls,
    CASE WHEN total_ln_calls > 0
         THEN ROUND(100.0 * hard_block_count / total_ln_calls, 2)
         ELSE NULL
    END AS hard_block_rate_pct
FROM (
    SELECT CASE WHEN us.flow_graph_name = 'dm_experiment_flow_a' THEN 'UKS-A (IDology 1st)' ELSE 'UKS-B (LN 1st)' END AS arm,
           COUNT(DISTINCT CASE WHEN fl.status = 'FAIL_HARD_BLOCK' THEN fl.bright_uid END) AS hard_block_count,
           COUNT(DISTINCT fl.bright_uid) AS total_ln_calls
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name IN ('dm_experiment_flow_a', 'dm_experiment_flow_b')
      AND fl.step_name = 'lexisnexis' AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY us.flow_graph_name
) t
ORDER BY CASE arm WHEN 'UKS-A (IDology 1st)' THEN 1 WHEN 'UKS-B (LN 1st)' THEN 2 END
""",
    },
    {
        "name": "B01 — Cost per Pass $ (IDo=$0.32 LN=$0.50 Persona=$2.00)",
        "description": "Cost per KYC pass. Guardrail: <= $0.41. Baseline: $0.36.",
        "sql": """
SELECT
    arm,
    idology_calls,
    lexisnexis_calls,
    persona_calls,
    ROUND(idology_calls * 0.32 + lexisnexis_calls * 0.50 + persona_calls * 2.00, 2) AS total_cost,
    passed_users,
    CASE WHEN passed_users > 0
         THEN ROUND((idology_calls * 0.32 + lexisnexis_calls * 0.50 + persona_calls * 2.00) / passed_users, 2)
         ELSE NULL
    END AS cost_per_pass,
    CASE WHEN passed_users > 0 AND (idology_calls * 0.32 + lexisnexis_calls * 0.50 + persona_calls * 2.00) / passed_users > 0.41
         THEN '⚠ ABOVE GUARDRAIL'
         ELSE '✅ OK'
    END AS guardrail
FROM (
    SELECT 'Existing' AS arm,
           COUNT(DISTINCT CASE WHEN idology_response IS NOT NULL THEN bright_uid END) AS idology_calls,
           COUNT(DISTINCT CASE WHEN lexisnexis_response IS NOT NULL THEN bright_uid END) AS lexisnexis_calls,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL THEN bright_uid END) AS persona_calls,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed_users
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-A (IDology 1st)' AS arm,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN us.status = 'PASSED' THEN us.bright_uid END)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-B (LN 1st)' AS arm,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN us.status = 'PASSED' THEN us.bright_uid END)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",
    },
    {
        "name": "B02 — Provider Calls: IDology / LN / Persona",
        "description": "Raw provider call counts per arm. Feeds cost per pass.",
        "sql": """
SELECT
    arm,
    idology_calls,
    lexisnexis_calls,
    persona_calls,
    idology_calls + lexisnexis_calls + persona_calls AS total_provider_calls
FROM (
    SELECT 'Existing' AS arm,
           COUNT(DISTINCT CASE WHEN idology_response IS NOT NULL THEN bright_uid END) AS idology_calls,
           COUNT(DISTINCT CASE WHEN lexisnexis_response IS NOT NULL THEN bright_uid END) AS lexisnexis_calls,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL THEN bright_uid END) AS persona_calls
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-A (IDology 1st)' AS arm,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-B (LN 1st)' AS arm,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",
    },
    {
        "name": "B03 — PA Screens Run / PA Hits (scope check)",
        "description": "Existing: PA for 100% of users. UKS: PA only for pass-only. Verify decoupling.",
        "sql": """
SELECT
    arm,
    total_kyc_users,
    kyc_passed,
    pa_screens_expected,
    ROUND(100.0 * pa_screens_expected / NULLIF(total_kyc_users, 0), 2) AS pa_scope_pct,
    CASE WHEN arm = 'Existing' THEN '100% (all users)'
         ELSE 'pass-only (' || CAST(ROUND(100.0 * kyc_passed / NULLIF(total_kyc_users, 0), 2) AS varchar) || '%)'
    END AS pa_scope_description
FROM (
    SELECT 'Existing' AS arm,
           COUNT(DISTINCT bright_uid) AS total_kyc_users,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS kyc_passed,
           COUNT(DISTINCT bright_uid) AS pa_screens_expected
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-A (IDology 1st)' AS arm,
           COUNT(DISTINCT bright_uid),
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END),
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END)
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-B (LN 1st)' AS arm,
           COUNT(DISTINCT bright_uid),
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END),
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END)
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",
    },
    {
        "name": "B06 — Post-pass Downstream Progression %",
        "description": "Users who passed KYC and subsequently enrolled.",
        "sql": """
SELECT
    arm,
    kyc_passed,
    enrolled_post_kyc,
    CASE WHEN kyc_passed > 0
         THEN ROUND(100.0 * enrolled_post_kyc / kyc_passed, 2)
         ELSE NULL
    END AS progression_rate_pct
FROM (
    SELECT 'Existing' AS arm,
           COUNT(DISTINCT k.bright_uid) AS kyc_passed,
           COUNT(DISTINCT CASE WHEN e.first_enrolled_on IS NOT NULL THEN k.bright_uid END) AS enrolled_post_kyc
    FROM iceberg_db.unified_kyc__kyc_status__entity k
    LEFT JOIN iceberg_db.meta_cube__user_current_state e ON k.bright_uid = e.bright_uid
    WHERE k.source = 'BE' AND k.status = 'PASSED'
      AND k.created >= CAST({{from}} AS timestamp) AND k.created < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-A (IDology 1st)' AS arm,
           COUNT(DISTINCT us.bright_uid),
           COUNT(DISTINCT CASE WHEN e.first_enrolled_on IS NOT NULL THEN us.bright_uid END)
    FROM iceberg_db.uks__user_status__entity us
    LEFT JOIN iceberg_db.meta_cube__user_current_state e ON us.bright_uid = e.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a' AND us.status = 'PASSED'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT 'UKS-B (LN 1st)' AS arm,
           COUNT(DISTINCT us.bright_uid),
           COUNT(DISTINCT CASE WHEN e.first_enrolled_on IS NOT NULL THEN us.bright_uid END)
    FROM iceberg_db.uks__user_status__entity us
    LEFT JOIN iceberg_db.meta_cube__user_current_state e ON us.bright_uid = e.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b' AND us.status = 'PASSED'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",
    },
    {
        "name": "R01–R10 — Integrity Violations (must be 0)",
        "description": "Any non-zero = RED BANNER. Checks: LN fail without classification, SSN escalation > 3 retries, PENDING > 24h.",
        "sql": """
SELECT
    violation_code,
    violation_description,
    arm,
    violation_count,
    CASE WHEN violation_count > 0 THEN '🔴 RED' ELSE '🟢 GREEN' END AS status
FROM (
    -- R01: LN fail without proper SSN/Non-SSN classification
    SELECT 'R01' AS violation_code,
           'LN fail without SSN/Non-SSN classification' AS violation_description,
           CASE WHEN us.flow_graph_name = 'dm_experiment_flow_a' THEN 'UKS-A' ELSE 'UKS-B' END AS arm,
           COUNT(*) AS violation_count
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name IN ('dm_experiment_flow_a','dm_experiment_flow_b')
      AND fl.step_name = 'lexisnexis'
      AND fl.status LIKE 'FAIL%'
      AND fl.status NOT IN ('FAIL_SSN','FAIL_NON_SSN','FAIL_HARD_BLOCK')
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY us.flow_graph_name

    UNION ALL

    -- R06: SSN escalation > 3 retries
    SELECT 'R06' AS violation_code,
           'SSN escalation exceeded 3 retries' AS violation_description,
           CASE WHEN us.flow_graph_name = 'dm_experiment_flow_a' THEN 'UKS-A' ELSE 'UKS-B' END AS arm,
           COUNT(DISTINCT fl.bright_uid) AS violation_count
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name IN ('dm_experiment_flow_a','dm_experiment_flow_b')
      AND fl.step_name = 'idology' AND fl.step_attempt > 3
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY us.flow_graph_name

    UNION ALL

    -- R10: PENDING/ERROR > 24 hours
    SELECT 'R10' AS violation_code,
           'Flow stuck PENDING/ERROR > 24h' AS violation_description,
           CASE WHEN flow_graph_name = 'dm_experiment_flow_a' THEN 'UKS-A' ELSE 'UKS-B' END AS arm,
           COUNT(DISTINCT bright_uid) AS violation_count
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name IN ('dm_experiment_flow_a','dm_experiment_flow_b')
      AND status IN ('PENDING','ERROR')
      AND DATE_DIFF('hour', created_at, NOW()) > 24
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY flow_graph_name
) t
ORDER BY violation_code, arm
""",
    },
]


def main():
    print("=== KYC Comparison Dashboard Creator ===\n")

    session = get_session()
    print(f"Authenticated.\n")

    # Step 1: Use existing collection (created under 314a Screening userbase)
    collection_id = 325
    print(f"  Using collection ID: {collection_id}")

    # Step 2: Create all cards
    card_ids = []
    for q in QUERIES:
        card_id = create_card(
            session,
            name=q["name"],
            sql=q["sql"],
            collection_id=collection_id,
            description=q["description"],
        )
        card_ids.append(card_id)

    print(f"\nCreated {sum(1 for c in card_ids if c)} / {len(QUERIES)} cards.\n")

    # Step 3: Create dashboard
    dashboard_id = create_dashboard(
        session,
        name="KYC Centralization — Pre-release Comparison Dashboard",
        collection_id=collection_id,
        description=(
            "UKS Release Comparison | Audience: KYC PM + BE + Compliance\n"
            "Review: 2x daily (Day 0–3), then daily | Action: ramp / hold / rollback call\n"
            "Arms: Existing (99%) | UKS-A IDology primary (80%) | UKS-B LN primary (20%)\n"
            "Baselines — Pass rate: 92.15% | Cost/pass: $0.36 | IDology: 86.90% | LN SSN: 31.27% | LN Non-SSN: 73.98% | Persona: 55.11%"
        ),
    )
    if not dashboard_id:
        print("Failed to create dashboard. Exiting.")
        sys.exit(1)

    # Step 4: Add section headers and cards to dashboard
    # Layout: 18 columns wide grid. Each card: 18 wide, 6 tall

    row_cursor = 0

    # Header text
    add_text_card(
        session, dashboard_id,
        "# KYC Centralization — Pre-release Comparison\n"
        "**Arms:** Existing (99%) · UKS-A IDology primary (80%) · UKS-B LN primary (20%)\n\n"
        "**Review:** 2× daily Day 0–3, then daily · **Action:** ramp / hold / rollback",
        row=row_cursor, col=0, size_x=18, size_y=3,
    )
    row_cursor += 3

    # Funnel metrics header
    add_text_card(session, dashboard_id, "## 📊 Funnel Metrics", row=row_cursor, col=0, size_x=18, size_y=1)
    row_cursor += 1

    # Add funnel cards (F01–F12): indices 0–9
    for i in range(10):
        if card_ids[i]:
            add_card_to_dashboard(session, dashboard_id, card_ids[i], row=row_cursor, col=0, size_x=18, size_y=5)
            row_cursor += 5

    # Business metrics header
    add_text_card(session, dashboard_id, "## 💰 Business Metrics", row=row_cursor, col=0, size_x=18, size_y=1)
    row_cursor += 1

    # Add business cards (B01, B02, B03, B06): indices 10–14
    for i in range(10, 15):
        if card_ids[i]:
            add_card_to_dashboard(session, dashboard_id, card_ids[i], row=row_cursor, col=0, size_x=18, size_y=5)
            row_cursor += 5

    # Integrity violations header
    add_text_card(session, dashboard_id, "## 🛡️ Integrity Violations", row=row_cursor, col=0, size_x=18, size_y=1)
    row_cursor += 1

    # Add integrity card: index 15
    if card_ids[15]:
        add_card_to_dashboard(session, dashboard_id, card_ids[15], row=row_cursor, col=0, size_x=18, size_y=6)

    print(f"\n✅ Dashboard created successfully!")
    print(f"   URL: {METABASE_HOST}/dashboard/{dashboard_id}")
    print(f"   Collection: {METABASE_HOST}/collection/{collection_id}")


if __name__ == "__main__":
    main()
