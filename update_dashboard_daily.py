"""
Update all KYC Comparison Dashboard cards to show day-on-day performance.
Each query now groups by date so you get daily trend lines.
"""

import os
import requests
import json

METABASE_HOST = os.environ["METABASE_HOST"]
METABASE_USERNAME = os.environ["METABASE_USERNAME"]
METABASE_PASSWORD = os.environ["METABASE_PASSWORD"]
DATABASE_ID = 2

TEMPLATE_TAGS = {
    "from": {
        "id": "from_date",
        "name": "from",
        "display-name": "From Date",
        "type": "date",
        "default": "2026-07-01",
        "required": True,
    },
    "to": {
        "id": "to_date",
        "name": "to",
        "display-name": "To Date",
        "type": "date",
        "default": "2026-07-09",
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


def update_card(session, card_id, sql, display="table"):
    payload = {
        "dataset_query": {
            "database": DATABASE_ID,
            "type": "native",
            "native": {
                "query": sql,
                "template-tags": TEMPLATE_TAGS,
            },
        },
        "display": display,
    }
    resp = requests.put(
        f"{METABASE_HOST}/api/card/{card_id}",
        headers={"X-Metabase-Session": session},
        json=payload,
        timeout=60,
    )
    if resp.status_code == 200:
        print(f"  ✅ Updated card {card_id}")
    else:
        print(f"  ❌ Card {card_id}: {resp.status_code} {resp.text[:200]}")


UPDATES = {
    # F01 — Enrollments Assigned + SRM (daily)
    8388: """
SELECT
    dt AS report_date,
    arm,
    enrollments,
    ROUND(100.0 * enrollments / SUM(enrollments) OVER (PARTITION BY dt), 2) AS pct_of_total
FROM (
    SELECT date_trunc('day', created) AS dt, 'Existing' AS arm, COUNT(DISTINCT bright_uid) AS enrollments
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp)
      AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', created_at) AS dt, 'UKS-A (IDology 1st)' AS arm, COUNT(DISTINCT bright_uid) AS enrollments
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', created_at) AS dt, 'UKS-B (LN 1st)' AS arm, COUNT(DISTINCT bright_uid) AS enrollments
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
) t
ORDER BY dt, CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",

    # F02 — Overall Pass Rate % (daily)
    8389: """
SELECT
    dt AS report_date,
    arm,
    total_decided,
    passed,
    CASE WHEN total_decided >= 50
         THEN ROUND(100.0 * passed / total_decided, 2)
         ELSE NULL
    END AS pass_rate_pct,
    ROUND(100.0 * passed / NULLIF(total_decided, 0), 2) AS pass_rate_raw,
    CASE WHEN total_decided < 50 THEN 'n<50' ELSE '' END AS note
FROM (
    SELECT date_trunc('day', created) AS dt, 'Existing' AS arm,
           COUNT(DISTINCT CASE WHEN status IN ('PASSED','FAILED') THEN bright_uid END) AS total_decided,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', created_at) AS dt, 'UKS-A (IDology 1st)' AS arm,
           COUNT(DISTINCT CASE WHEN status IN ('PASSED','FAILED') THEN bright_uid END),
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END)
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', created_at) AS dt, 'UKS-B (LN 1st)' AS arm,
           COUNT(DISTINCT CASE WHEN status IN ('PASSED','FAILED') THEN bright_uid END),
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END)
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
) t
ORDER BY dt, CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",

    # F03 — Decided: Pass / Decline / In-progress (daily)
    8390: """
SELECT
    dt AS report_date,
    arm,
    SUM(CASE WHEN status = 'PASSED' THEN 1 ELSE 0 END) AS passed,
    SUM(CASE WHEN status = 'FAILED' THEN 1 ELSE 0 END) AS declined,
    SUM(CASE WHEN status IN ('PENDING','ERROR') THEN 1 ELSE 0 END) AS in_progress,
    COUNT(*) AS total
FROM (
    SELECT date_trunc('day', created) AS dt, 'Existing' AS arm, bright_uid, status
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT date_trunc('day', created_at) AS dt, 'UKS-A (IDology 1st)' AS arm, bright_uid, status
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT date_trunc('day', created_at) AS dt, 'UKS-B (LN 1st)' AS arm, bright_uid, status
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
GROUP BY dt, arm
ORDER BY dt, CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",

    # F04 — KYC Initiated (daily)
    8391: """
SELECT
    dt AS report_date,
    arm,
    kyc_initiated
FROM (
    SELECT date_trunc('day', created) AS dt, 'Existing' AS arm, COUNT(DISTINCT bright_uid) AS kyc_initiated
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', created_at) AS dt, 'UKS-A (IDology 1st)' AS arm, COUNT(DISTINCT bright_uid)
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', created_at) AS dt, 'UKS-B (LN 1st)' AS arm, COUNT(DISTINCT bright_uid)
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
) t
ORDER BY dt, CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",

    # F05 — Primary Provider Pass Rate % (daily)
    8392: """
SELECT
    dt AS report_date,
    arm,
    primary_provider,
    total_at_primary,
    passed_at_primary,
    CASE WHEN total_at_primary > 0
         THEN ROUND(100.0 * passed_at_primary / total_at_primary, 2)
         ELSE NULL
    END AS primary_pass_rate_pct
FROM (
    SELECT date_trunc('day', created) AS dt, 'Existing' AS arm, 'IDology' AS primary_provider,
           COUNT(DISTINCT bright_uid) AS total_at_primary,
           COUNT(DISTINCT CASE WHEN json_extract_scalar(idology_response, '$.response.summary-result.key') = 'id.success' THEN bright_uid END) AS passed_at_primary
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE' AND idology_response IS NOT NULL
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', us.created_at) AS dt, 'UKS-A (IDology 1st)' AS arm, 'IDology' AS primary_provider,
           COUNT(DISTINCT fl.bright_uid),
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a' AND fl.step_name = 'idology' AND fl.is_initial_step = true AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', us.created_at) AS dt, 'UKS-B (LN 1st)' AS arm, 'LexisNexis' AS primary_provider,
           COUNT(DISTINCT fl.bright_uid),
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b' AND fl.step_name = 'lexisnexis' AND fl.is_initial_step = true AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
) t
ORDER BY dt, CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",

    # F06 — Fallback Provider Pass Rate (SSN / Non-SSN) (daily)
    8393: """
SELECT
    dt AS report_date,
    arm,
    fallback_provider,
    failure_type,
    cnt AS users
FROM (
    SELECT date_trunc('day', us.created_at) AS dt, 'UKS-A (IDology 1st)' AS arm, 'LexisNexis' AS fallback_provider,
           CASE
               WHEN fl.status = 'FAIL_SSN' THEN 'SSN Fail'
               WHEN fl.status = 'FAIL_NON_SSN' THEN 'Non-SSN Fail'
               WHEN fl.status = 'FAIL_HARD_BLOCK' THEN 'Hard Block'
               WHEN fl.status = 'PASS' THEN 'Pass'
               ELSE fl.status
           END AS failure_type,
           COUNT(DISTINCT fl.bright_uid) AS cnt
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a' AND fl.step_name = 'lexisnexis' AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1, fl.status
    UNION ALL
    SELECT date_trunc('day', us.created_at) AS dt, 'UKS-B (LN 1st)' AS arm, 'IDology' AS fallback_provider,
           CASE
               WHEN fl.status IN ('FAIL_SSN','FAIL_SSN|FAIL_MOB') THEN 'SSN Fail'
               WHEN fl.status = 'FAIL' THEN 'Non-SSN Fail'
               WHEN fl.status = 'PASS' THEN 'Pass'
               ELSE fl.status
           END AS failure_type,
           COUNT(DISTINCT fl.bright_uid) AS cnt
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b' AND fl.step_name = 'idology' AND fl.is_initial_step = false AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1, fl.status
) t
ORDER BY dt, arm, failure_type
""",

    # F08/F09 — Persona IDV (daily)
    8394: """
SELECT
    dt AS report_date,
    arm,
    triggered,
    completed,
    abandoned,
    CASE WHEN triggered > 0 THEN ROUND(100.0 * completed / triggered, 2) ELSE NULL END AS completion_rate_pct
FROM (
    SELECT date_trunc('day', created) AS dt, 'Existing' AS arm,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL THEN bright_uid END) AS triggered,
           COUNT(DISTINCT CASE WHEN persona_response IS NOT NULL THEN bright_uid END) AS completed,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL AND persona_response IS NULL THEN bright_uid END) AS abandoned
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', us.created_at) AS dt, 'UKS-A (IDology 1st)' AS arm,
           COUNT(DISTINCT fl.bright_uid),
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.status IN ('FAIL','PENDING') THEN fl.bright_uid END)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a' AND fl.step_name = 'persona_idv'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', us.created_at) AS dt, 'UKS-B (LN 1st)' AS arm,
           COUNT(DISTINCT fl.bright_uid),
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.status IN ('FAIL','PENDING') THEN fl.bright_uid END)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b' AND fl.step_name = 'persona_idv'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
) t
ORDER BY dt, CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",

    # F10 — SSN Escalation (daily)
    8395: """
SELECT
    date_trunc('day', us.created_at) AS report_date,
    CASE WHEN us.flow_graph_name = 'dm_experiment_flow_a' THEN 'UKS-A (IDology 1st)' ELSE 'UKS-B (LN 1st)' END AS arm,
    COUNT(DISTINCT fl.bright_uid) AS ssn_escalation_triggered,
    COUNT(DISTINCT CASE WHEN fl.status = 'DIFFERENT_INPUT' THEN fl.bright_uid END) AS restarted_to_idology,
    COUNT(DISTINCT CASE WHEN us.status = 'FAILED' AND fl.step_attempt >= 3 THEN fl.bright_uid END) AS declined_max_retries,
    ARRAY_JOIN(ARRAY_AGG(DISTINCT fl.bright_uid), ', ') AS case_bright_uids
FROM iceberg_db.uks__flow_log__entity fl
JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
WHERE us.flow_graph_name IN ('dm_experiment_flow_a', 'dm_experiment_flow_b')
  AND fl.step_name = 'idology' AND fl.step_attempt > 1
  AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
GROUP BY 1, us.flow_graph_name
ORDER BY 1, 2
""",

    # F11 — E2E Time to Decision P50 / P95 (daily)
    8396: """
SELECT
    dt AS report_date,
    arm,
    APPROX_PERCENTILE(seconds_to_decision, 0.50) AS p50_seconds,
    APPROX_PERCENTILE(seconds_to_decision, 0.95) AS p95_seconds,
    COUNT(*) AS sample_size
FROM (
    SELECT date_trunc('day', created) AS dt, 'Existing' AS arm,
           DATE_DIFF('second', created, decided_at) AS seconds_to_decision
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE' AND status IN ('PASSED','FAILED') AND decided_at IS NOT NULL
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT date_trunc('day', created_at) AS dt, 'UKS-A (IDology 1st)' AS arm,
           DATE_DIFF('second', created_at, decided_at)
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a' AND status IN ('PASSED','FAILED') AND decided_at IS NOT NULL
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    UNION ALL
    SELECT date_trunc('day', created_at) AS dt, 'UKS-B (LN 1st)' AS arm,
           DATE_DIFF('second', created_at, decided_at)
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b' AND status IN ('PASSED','FAILED') AND decided_at IS NOT NULL
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
GROUP BY dt, arm
ORDER BY dt, CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",

    # F12 — Hard Block Count LN (daily)
    8397: """
SELECT
    date_trunc('day', us.created_at) AS report_date,
    CASE WHEN us.flow_graph_name = 'dm_experiment_flow_a' THEN 'UKS-A (IDology 1st)' ELSE 'UKS-B (LN 1st)' END AS arm,
    COUNT(DISTINCT CASE WHEN fl.status = 'FAIL_HARD_BLOCK' THEN fl.bright_uid END) AS hard_block_count,
    COUNT(DISTINCT fl.bright_uid) AS total_ln_calls,
    CASE WHEN COUNT(DISTINCT fl.bright_uid) > 0
         THEN ROUND(100.0 * COUNT(DISTINCT CASE WHEN fl.status = 'FAIL_HARD_BLOCK' THEN fl.bright_uid END) / COUNT(DISTINCT fl.bright_uid), 2)
         ELSE NULL
    END AS hard_block_rate_pct
FROM iceberg_db.uks__flow_log__entity fl
JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
WHERE us.flow_graph_name IN ('dm_experiment_flow_a', 'dm_experiment_flow_b')
  AND fl.step_name = 'lexisnexis' AND fl.status != 'PENDING'
  AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
GROUP BY 1, us.flow_graph_name
ORDER BY 1, 2
""",

    # B01 — Cost per Pass (daily)
    8398: """
SELECT
    dt AS report_date,
    arm,
    idology_calls,
    lexisnexis_calls,
    persona_calls,
    ROUND(idology_calls * 0.32 + lexisnexis_calls * 0.50 + persona_calls * 2.00, 2) AS total_cost,
    passed_users,
    CASE WHEN passed_users > 0
         THEN ROUND((idology_calls * 0.32 + lexisnexis_calls * 0.50 + persona_calls * 2.00) / passed_users, 2)
         ELSE NULL
    END AS cost_per_pass
FROM (
    SELECT date_trunc('day', created) AS dt, 'Existing' AS arm,
           COUNT(DISTINCT CASE WHEN idology_response IS NOT NULL THEN bright_uid END) AS idology_calls,
           COUNT(DISTINCT CASE WHEN lexisnexis_response IS NOT NULL THEN bright_uid END) AS lexisnexis_calls,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL THEN bright_uid END) AS persona_calls,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed_users
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', us.created_at) AS dt, 'UKS-A (IDology 1st)' AS arm,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN us.status = 'PASSED' THEN us.bright_uid END)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', us.created_at) AS dt, 'UKS-B (LN 1st)' AS arm,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN us.status = 'PASSED' THEN us.bright_uid END)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
) t
ORDER BY dt, CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",

    # B02 — Provider Calls (daily)
    8399: """
SELECT
    dt AS report_date,
    arm,
    idology_calls,
    lexisnexis_calls,
    persona_calls,
    idology_calls + lexisnexis_calls + persona_calls AS total_provider_calls
FROM (
    SELECT date_trunc('day', created) AS dt, 'Existing' AS arm,
           COUNT(DISTINCT CASE WHEN idology_response IS NOT NULL THEN bright_uid END) AS idology_calls,
           COUNT(DISTINCT CASE WHEN lexisnexis_response IS NOT NULL THEN bright_uid END) AS lexisnexis_calls,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL THEN bright_uid END) AS persona_calls
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', us.created_at) AS dt, 'UKS-A (IDology 1st)' AS arm,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', us.created_at) AS dt, 'UKS-B (LN 1st)' AS arm,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
) t
ORDER BY dt, CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",

    # B03 — PA Screens Run / PA Hits (daily)
    8400: """
SELECT
    dt AS report_date,
    arm,
    total_kyc_users,
    kyc_passed,
    pa_screens_expected,
    CASE WHEN arm LIKE 'Existing%' THEN '100% (all users)'
         ELSE 'pass-only (' || CAST(ROUND(100.0 * kyc_passed / NULLIF(total_kyc_users, 0), 2) AS varchar) || '%)'
    END AS pa_scope
FROM (
    SELECT date_trunc('day', created) AS dt, 'Existing' AS arm,
           COUNT(DISTINCT bright_uid) AS total_kyc_users,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS kyc_passed,
           COUNT(DISTINCT bright_uid) AS pa_screens_expected
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp) AND created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', created_at) AS dt, 'UKS-A (IDology 1st)' AS arm,
           COUNT(DISTINCT bright_uid),
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END),
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END)
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', created_at) AS dt, 'UKS-B (LN 1st)' AS arm,
           COUNT(DISTINCT bright_uid),
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END),
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END)
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
) t
ORDER BY dt, CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",

    # B06 — Post-pass Downstream Progression (daily)
    8401: """
SELECT
    dt AS report_date,
    arm,
    kyc_passed,
    enrolled_post_kyc,
    CASE WHEN kyc_passed > 0 THEN ROUND(100.0 * enrolled_post_kyc / kyc_passed, 2) ELSE NULL END AS progression_rate_pct
FROM (
    SELECT date_trunc('day', k.created) AS dt, 'Existing' AS arm,
           COUNT(DISTINCT k.bright_uid) AS kyc_passed,
           COUNT(DISTINCT CASE WHEN e.first_enrolled_on IS NOT NULL THEN k.bright_uid END) AS enrolled_post_kyc
    FROM iceberg_db.unified_kyc__kyc_status__entity k
    LEFT JOIN iceberg_db.meta_cube__user_current_state e ON k.bright_uid = e.bright_uid
    WHERE k.source = 'BE' AND k.status = 'PASSED'
      AND k.created >= CAST({{from}} AS timestamp) AND k.created < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', us.created_at) AS dt, 'UKS-A (IDology 1st)' AS arm,
           COUNT(DISTINCT us.bright_uid),
           COUNT(DISTINCT CASE WHEN e.first_enrolled_on IS NOT NULL THEN us.bright_uid END)
    FROM iceberg_db.uks__user_status__entity us
    LEFT JOIN iceberg_db.meta_cube__user_current_state e ON us.bright_uid = e.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a' AND us.status = 'PASSED'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
    UNION ALL
    SELECT date_trunc('day', us.created_at) AS dt, 'UKS-B (LN 1st)' AS arm,
           COUNT(DISTINCT us.bright_uid),
           COUNT(DISTINCT CASE WHEN e.first_enrolled_on IS NOT NULL THEN us.bright_uid END)
    FROM iceberg_db.uks__user_status__entity us
    LEFT JOIN iceberg_db.meta_cube__user_current_state e ON us.bright_uid = e.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b' AND us.status = 'PASSED'
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1
) t
ORDER BY dt, CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A (IDology 1st)' THEN 2 WHEN 'UKS-B (LN 1st)' THEN 3 END
""",

    # R01–R10 — Integrity Violations (daily)
    8402: """
SELECT
    dt AS report_date,
    violation_code,
    violation_description,
    arm,
    violation_count,
    CASE WHEN violation_count > 0 THEN 'RED' ELSE 'GREEN' END AS status
FROM (
    SELECT date_trunc('day', us.created_at) AS dt,
           'R01' AS violation_code,
           'LN fail without SSN/Non-SSN classification' AS violation_description,
           CASE WHEN us.flow_graph_name = 'dm_experiment_flow_a' THEN 'UKS-A' ELSE 'UKS-B' END AS arm,
           COUNT(*) AS violation_count
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name IN ('dm_experiment_flow_a','dm_experiment_flow_b')
      AND fl.step_name = 'lexisnexis' AND fl.status LIKE 'FAIL%'
      AND fl.status NOT IN ('FAIL_SSN','FAIL_NON_SSN','FAIL_HARD_BLOCK')
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1, us.flow_graph_name

    UNION ALL

    SELECT date_trunc('day', us.created_at) AS dt,
           'R06' AS violation_code,
           'SSN escalation exceeded 3 retries' AS violation_description,
           CASE WHEN us.flow_graph_name = 'dm_experiment_flow_a' THEN 'UKS-A' ELSE 'UKS-B' END AS arm,
           COUNT(DISTINCT fl.bright_uid) AS violation_count
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name IN ('dm_experiment_flow_a','dm_experiment_flow_b')
      AND fl.step_name = 'idology' AND fl.step_attempt > 3
      AND us.created_at >= CAST({{from}} AS timestamp) AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1, us.flow_graph_name

    UNION ALL

    SELECT date_trunc('day', created_at) AS dt,
           'R10' AS violation_code,
           'Flow stuck PENDING/ERROR > 24h' AS violation_description,
           CASE WHEN flow_graph_name = 'dm_experiment_flow_a' THEN 'UKS-A' ELSE 'UKS-B' END AS arm,
           COUNT(DISTINCT bright_uid) AS violation_count
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name IN ('dm_experiment_flow_a','dm_experiment_flow_b')
      AND status IN ('PENDING','ERROR') AND DATE_DIFF('hour', created_at, NOW()) > 24
      AND created_at >= CAST({{from}} AS timestamp) AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY 1, flow_graph_name
) t
ORDER BY dt, violation_code, arm
""",
}


def main():
    print("=== Updating all cards to day-on-day format ===\n")
    session = get_session()
    print("Authenticated.\n")

    for card_id, sql in UPDATES.items():
        update_card(session, card_id, sql)

    print(f"\nDone! All 15 cards updated to daily breakdown.")
    print(f"Dashboard: https://cosmos-metabase.brightmoney.co/dashboard/346")


if __name__ == "__main__":
    main()
