-- ============================================================================
-- KYC Centralization + Flow Revamp — Pre-release Comparison Dashboard
-- Arms: Existing (99%) | UKS-A IDology Primary (80%) | UKS-B LN Primary (20%)
-- Review: 2x daily (Day 0–3), then daily
-- ============================================================================
-- Date filter: {{from}} and {{to}} parameters in Metabase

-- ============================================================================
-- F01: Enrollments Assigned (count) + SRM Status
-- ============================================================================
-- Shows enrollment volume per arm and SRM (Sample Ratio Mismatch) check
-- SRM: expected ratio UKS-A:UKS-B = 80:20 = 4:1

SELECT
    arm,
    enrollments,
    ROUND(100.0 * enrollments / SUM(enrollments) OVER (), 2) AS pct_of_total,
    CASE
        WHEN arm = 'Existing' THEN NULL
        ELSE ROUND(100.0 * enrollments / NULLIF(SUM(CASE WHEN arm != 'Existing' THEN enrollments END) OVER (), 0), 2)
    END AS pct_within_uks,
    CASE
        WHEN arm = 'UKS-A' THEN ROUND(100.0 * enrollments / NULLIF(
            (SELECT COUNT(DISTINCT bright_uid) FROM iceberg_db.uks__user_status__entity
             WHERE flow_graph_name = 'dm_experiment_flow_b'
               AND created_at >= CAST({{from}} AS timestamp)
               AND created_at < CAST({{to}} AS timestamp) + interval '1' day), 0), 2)
        ELSE NULL
    END AS srm_ratio_vs_b
FROM (
    -- Existing: users who went through BE KYC in the date range
    SELECT 'Existing' AS arm, COUNT(DISTINCT bright_uid) AS enrollments
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp)
      AND created < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-A: IDology primary (dm_experiment_flow_a)
    SELECT 'UKS-A' AS arm, COUNT(DISTINCT bright_uid) AS enrollments
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-B: LN primary (dm_experiment_flow_b)
    SELECT 'UKS-B' AS arm, COUNT(DISTINCT bright_uid) AS enrollments
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A' THEN 2 WHEN 'UKS-B' THEN 3 END;


-- ============================================================================
-- F04: KYC Initiated (count)
-- ============================================================================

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

    SELECT 'UKS-A' AS arm, COUNT(DISTINCT bright_uid) AS kyc_initiated
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    SELECT 'UKS-B' AS arm, COUNT(DISTINCT bright_uid) AS kyc_initiated
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A' THEN 2 WHEN 'UKS-B' THEN 3 END;


-- ============================================================================
-- F03: Decided — Pass / Decline / In-progress (counts)
-- ============================================================================

SELECT
    arm,
    SUM(CASE WHEN status = 'PASSED' THEN 1 ELSE 0 END) AS passed,
    SUM(CASE WHEN status = 'FAILED' THEN 1 ELSE 0 END) AS declined,
    SUM(CASE WHEN status IN ('PENDING', 'ERROR') THEN 1 ELSE 0 END) AS in_progress,
    COUNT(*) AS total
FROM (
    -- Existing
    SELECT 'Existing' AS arm, bright_uid, status
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp)
      AND created < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-A
    SELECT 'UKS-A' AS arm, bright_uid, status
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-B
    SELECT 'UKS-B' AS arm, bright_uid, status
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
GROUP BY arm
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A' THEN 2 WHEN 'UKS-B' THEN 3 END;


-- ============================================================================
-- F02: Overall Pass Rate % (grey out until n >= 50 decided)
-- ============================================================================

SELECT
    arm,
    total_decided,
    passed,
    CASE WHEN total_decided >= 50
         THEN ROUND(100.0 * passed / total_decided, 2)
         ELSE NULL
    END AS pass_rate_pct,
    CASE WHEN total_decided < 50
         THEN 'n < 50 — insufficient sample'
         ELSE NULL
    END AS note
FROM (
    -- Existing
    SELECT 'Existing' AS arm,
           COUNT(DISTINCT CASE WHEN status IN ('PASSED','FAILED') THEN bright_uid END) AS total_decided,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp)
      AND created < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-A
    SELECT 'UKS-A' AS arm,
           COUNT(DISTINCT CASE WHEN status IN ('PASSED','FAILED') THEN bright_uid END) AS total_decided,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-B
    SELECT 'UKS-B' AS arm,
           COUNT(DISTINCT CASE WHEN status IN ('PASSED','FAILED') THEN bright_uid END) AS total_decided,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A' THEN 2 WHEN 'UKS-B' THEN 3 END;


-- ============================================================================
-- F05/F06: Primary Provider Pass Rate %
-- ============================================================================
-- Existing & UKS-A: IDology is primary
-- UKS-B: LexisNexis is primary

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
    -- Existing: IDology primary — parse from idology_response in unified_kyc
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

    -- UKS-A: IDology primary
    SELECT 'UKS-A' AS arm,
           'IDology' AS primary_provider,
           COUNT(DISTINCT fl.bright_uid) AS total_at_primary,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS passed_at_primary
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND fl.step_name = 'idology'
      AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-B: LexisNexis primary
    SELECT 'UKS-B' AS arm,
           'LexisNexis' AS primary_provider,
           COUNT(DISTINCT fl.bright_uid) AS total_at_primary,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS passed_at_primary
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND fl.step_name = 'lexisnexis'
      AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A' THEN 2 WHEN 'UKS-B' THEN 3 END;


-- ============================================================================
-- F05/F06: Fallback Provider Pass Rate % (SSN / Non-SSN breakdown)
-- ============================================================================
-- Existing & UKS-A: LexisNexis is fallback
-- UKS-B: IDology is fallback

SELECT
    arm,
    fallback_provider,
    failure_type,
    total_at_fallback,
    passed_at_fallback,
    CASE WHEN total_at_fallback > 0
         THEN ROUND(100.0 * passed_at_fallback / total_at_fallback, 2)
         ELSE NULL
    END AS fallback_pass_rate_pct
FROM (
    -- UKS-A: LexisNexis fallback with SSN/Non-SSN breakdown
    SELECT 'UKS-A' AS arm,
           'LexisNexis' AS fallback_provider,
           CASE
               WHEN fl.status = 'FAIL_SSN' THEN 'SSN Fail'
               WHEN fl.status = 'FAIL_NON_SSN' THEN 'Non-SSN Fail'
               WHEN fl.status = 'PASS' THEN 'Pass'
               ELSE fl.status
           END AS failure_type,
           COUNT(DISTINCT fl.bright_uid) AS total_at_fallback,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS passed_at_fallback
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

    -- UKS-B: IDology fallback
    SELECT 'UKS-B' AS arm,
           'IDology' AS fallback_provider,
           CASE
               WHEN fl.status IN ('FAIL_SSN', 'FAIL_SSN|FAIL_MOB') THEN 'SSN Fail'
               WHEN fl.status = 'FAIL' THEN 'Non-SSN Fail'
               WHEN fl.status = 'PASS' THEN 'Pass'
               ELSE fl.status
           END AS failure_type,
           COUNT(DISTINCT fl.bright_uid) AS total_at_fallback,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS passed_at_fallback
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND fl.step_name = 'idology'
      AND fl.status != 'PENDING'
      AND fl.is_initial_step = false  -- fallback, not primary
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY fl.status
) t
ORDER BY arm, failure_type;


-- ============================================================================
-- F08/F09: Persona IDV — Triggered / Completed / Abandoned
-- ============================================================================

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
    -- Existing: Persona from unified_kyc where persona response exists
    SELECT 'Existing' AS arm,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL THEN bright_uid END) AS triggered,
           COUNT(DISTINCT CASE WHEN persona_response IS NOT NULL
                                AND json_extract_scalar(persona_response, '$.status') = 'completed'
                           THEN bright_uid END) AS completed,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL
                                AND (persona_response IS NULL
                                     OR json_extract_scalar(persona_response, '$.status') != 'completed')
                           THEN bright_uid END) AS abandoned
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp)
      AND created < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-A: Persona step
    SELECT 'UKS-A' AS arm,
           COUNT(DISTINCT fl.bright_uid) AS triggered,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS completed,
           COUNT(DISTINCT CASE WHEN fl.status IN ('FAIL', 'PENDING') THEN fl.bright_uid END) AS abandoned
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND fl.step_name = 'persona_idv'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-B: Persona step
    SELECT 'UKS-B' AS arm,
           COUNT(DISTINCT fl.bright_uid) AS triggered,
           COUNT(DISTINCT CASE WHEN fl.status = 'PASS' THEN fl.bright_uid END) AS completed,
           COUNT(DISTINCT CASE WHEN fl.status IN ('FAIL', 'PENDING') THEN fl.bright_uid END) AS abandoned
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND fl.step_name = 'persona_idv'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A' THEN 2 WHEN 'UKS-B' THEN 3 END;


-- ============================================================================
-- F10: SSN Escalation — Triggered / Restart / Decline
-- ============================================================================
-- SSN Escalation is specific to UKS flows (LN SSN fail → Persona pass → SSN re-entry)

SELECT
    arm,
    ssn_escalation_triggered,
    restarted_idology,
    declined,
    COALESCE(case_ids, '') AS case_ids
FROM (
    -- UKS-A
    SELECT 'UKS-A' AS arm,
           COUNT(DISTINCT CASE WHEN fl.status = 'DIFFERENT_INPUT' OR fl.status = 'FAIL' THEN fl.bright_uid END) AS ssn_escalation_triggered,
           COUNT(DISTINCT CASE WHEN fl.status = 'DIFFERENT_INPUT' THEN fl.bright_uid END) AS restarted_idology,
           COUNT(DISTINCT CASE WHEN fl.status = 'FAIL' THEN fl.bright_uid END) AS declined,
           ARRAY_JOIN(ARRAY_AGG(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.step_attempt > 1 THEN fl.bright_uid END), ', ') AS case_ids
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND fl.step_name = 'idology'
      AND fl.status = 'DIFFERENT_INPUT'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-B
    SELECT 'UKS-B' AS arm,
           COUNT(DISTINCT CASE WHEN fl.status = 'DIFFERENT_INPUT' OR fl.status = 'FAIL' THEN fl.bright_uid END) AS ssn_escalation_triggered,
           COUNT(DISTINCT CASE WHEN fl.status = 'DIFFERENT_INPUT' THEN fl.bright_uid END) AS restarted_idology,
           COUNT(DISTINCT CASE WHEN fl.status = 'FAIL' THEN fl.bright_uid END) AS declined,
           ARRAY_JOIN(ARRAY_AGG(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.step_attempt > 1 THEN fl.bright_uid END), ', ') AS case_ids
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND fl.step_name = 'idology'
      AND fl.status = 'DIFFERENT_INPUT'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'UKS-A' THEN 1 WHEN 'UKS-B' THEN 2 END;


-- ============================================================================
-- F12: Hard Block Count (LexisNexis)
-- ============================================================================

SELECT
    arm,
    hard_block_count,
    total_ln_calls,
    CASE WHEN total_ln_calls > 0
         THEN ROUND(100.0 * hard_block_count / total_ln_calls, 2)
         ELSE NULL
    END AS hard_block_rate_pct
FROM (
    -- UKS-A: LN in fallback position
    SELECT 'UKS-A' AS arm,
           COUNT(DISTINCT CASE WHEN fl.status = 'FAIL_HARD_BLOCK' THEN fl.bright_uid END) AS hard_block_count,
           COUNT(DISTINCT fl.bright_uid) AS total_ln_calls
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND fl.step_name = 'lexisnexis'
      AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-B: LN in primary position
    SELECT 'UKS-B' AS arm,
           COUNT(DISTINCT CASE WHEN fl.status = 'FAIL_HARD_BLOCK' THEN fl.bright_uid END) AS hard_block_count,
           COUNT(DISTINCT fl.bright_uid) AS total_ln_calls
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND fl.step_name = 'lexisnexis'
      AND fl.status != 'PENDING'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'UKS-A' THEN 1 WHEN 'UKS-B' THEN 2 END;


-- ============================================================================
-- F11: E2E Time to Decision P50 / P95 (auto path — excludes Persona/SSN Escalation)
-- ============================================================================

SELECT
    arm,
    APPROX_PERCENTILE(seconds_to_decision, 0.50) AS p50_seconds,
    APPROX_PERCENTILE(seconds_to_decision, 0.95) AS p95_seconds,
    COUNT(*) AS sample_size
FROM (
    -- Existing
    SELECT 'Existing' AS arm,
           DATE_DIFF('second', created, decided_at) AS seconds_to_decision
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND status IN ('PASSED', 'FAILED')
      AND decided_at IS NOT NULL
      AND persona_inquiry_id IS NULL  -- auto path only
      AND created >= CAST({{from}} AS timestamp)
      AND created < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-A
    SELECT 'UKS-A' AS arm,
           DATE_DIFF('second', us.created_at, us.decided_at) AS seconds_to_decision
    FROM iceberg_db.uks__user_status__entity us
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND us.status IN ('PASSED', 'FAILED')
      AND us.decided_at IS NOT NULL
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-B
    SELECT 'UKS-B' AS arm,
           DATE_DIFF('second', us.created_at, us.decided_at) AS seconds_to_decision
    FROM iceberg_db.uks__user_status__entity us
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND us.status IN ('PASSED', 'FAILED')
      AND us.decided_at IS NOT NULL
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
GROUP BY arm
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A' THEN 2 WHEN 'UKS-B' THEN 3 END;


-- ============================================================================
-- B03: PA Screens Run / PA Hits
-- ============================================================================
-- Existing: PA runs for all users (100%)
-- UKS: PA runs only for users who achieved KYC Pass

SELECT
    arm,
    pa_screens_run,
    pa_hits,
    kyc_passed_users,
    CASE WHEN kyc_passed_users > 0
         THEN ROUND(100.0 * pa_screens_run / kyc_passed_users, 2)
         ELSE NULL
    END AS pa_scope_pct
FROM (
    -- Existing: all users get PA screened
    SELECT 'Existing' AS arm,
           COUNT(DISTINCT bright_uid) AS pa_screens_run,
           0 AS pa_hits,  -- PA hit data not available in unified_kyc; placeholder
           COUNT(DISTINCT bright_uid) AS kyc_passed_users
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp)
      AND created < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-A: PA only for PASSED users
    SELECT 'UKS-A' AS arm,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS pa_screens_run,
           0 AS pa_hits,  -- TODO: add pa_review_required flag when available
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS kyc_passed_users
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_a'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-B
    SELECT 'UKS-B' AS arm,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS pa_screens_run,
           0 AS pa_hits,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS kyc_passed_users
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name = 'dm_experiment_flow_b'
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A' THEN 2 WHEN 'UKS-B' THEN 3 END;


-- ============================================================================
-- B02: Provider Calls — IDology / LN / Persona (counts)
-- ============================================================================

SELECT
    arm,
    idology_calls,
    lexisnexis_calls,
    persona_calls,
    idology_calls + lexisnexis_calls + persona_calls AS total_calls
FROM (
    -- Existing: derive from unified_kyc response fields
    SELECT 'Existing' AS arm,
           COUNT(DISTINCT CASE WHEN idology_response IS NOT NULL THEN bright_uid END) AS idology_calls,
           COUNT(DISTINCT CASE WHEN lexisnexis_response IS NOT NULL THEN bright_uid END) AS lexisnexis_calls,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL THEN bright_uid END) AS persona_calls
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp)
      AND created < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-A
    SELECT 'UKS-A' AS arm,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS idology_calls,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS lexisnexis_calls,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS persona_calls
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-B
    SELECT 'UKS-B' AS arm,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS idology_calls,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS lexisnexis_calls,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END) AS persona_calls
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A' THEN 2 WHEN 'UKS-B' THEN 3 END;


-- ============================================================================
-- B01: Cost per Pass $ (weekly)
-- ============================================================================
-- Pricing: IDology = $0.32, LexisNexis = $0.50, Persona IDV = $2.00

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
    CASE
         WHEN passed_users > 0
              AND (idology_calls * 0.32 + lexisnexis_calls * 0.50 + persona_calls * 2.00) / passed_users > 0.41
         THEN 'ABOVE GUARDRAIL ($0.41)'
         ELSE 'OK'
    END AS guardrail_status
FROM (
    -- Existing
    SELECT 'Existing' AS arm,
           COUNT(DISTINCT CASE WHEN idology_response IS NOT NULL THEN bright_uid END) AS idology_calls,
           COUNT(DISTINCT CASE WHEN lexisnexis_response IS NOT NULL THEN bright_uid END) AS lexisnexis_calls,
           COUNT(DISTINCT CASE WHEN persona_inquiry_id IS NOT NULL THEN bright_uid END) AS persona_calls,
           COUNT(DISTINCT CASE WHEN status = 'PASSED' THEN bright_uid END) AS passed_users
    FROM iceberg_db.unified_kyc__kyc_status__entity
    WHERE source = 'BE'
      AND created >= CAST({{from}} AS timestamp)
      AND created < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-A
    SELECT 'UKS-A' AS arm,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN us.status = 'PASSED' THEN us.bright_uid END)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-B
    SELECT 'UKS-B' AS arm,
           COUNT(DISTINCT CASE WHEN fl.step_name = 'idology' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'lexisnexis' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN fl.step_name = 'persona_idv' AND fl.status != 'PENDING' THEN fl.bright_uid END),
           COUNT(DISTINCT CASE WHEN us.status = 'PASSED' THEN us.bright_uid END)
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A' THEN 2 WHEN 'UKS-B' THEN 3 END;


-- ============================================================================
-- B06: Post-pass Downstream Progression %
-- ============================================================================
-- Users who passed KYC and then enrolled (first_enrolled_on IS NOT NULL)

SELECT
    arm,
    kyc_passed,
    enrolled_post_kyc,
    CASE WHEN kyc_passed > 0
         THEN ROUND(100.0 * enrolled_post_kyc / kyc_passed, 2)
         ELSE NULL
    END AS progression_rate_pct
FROM (
    -- Existing
    SELECT 'Existing' AS arm,
           COUNT(DISTINCT k.bright_uid) AS kyc_passed,
           COUNT(DISTINCT CASE WHEN e.first_enrolled_on IS NOT NULL THEN k.bright_uid END) AS enrolled_post_kyc
    FROM iceberg_db.unified_kyc__kyc_status__entity k
    LEFT JOIN iceberg_db.meta_cube__user_current_state e ON k.bright_uid = e.bright_uid
    WHERE k.source = 'BE'
      AND k.status = 'PASSED'
      AND k.created >= CAST({{from}} AS timestamp)
      AND k.created < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-A
    SELECT 'UKS-A' AS arm,
           COUNT(DISTINCT us.bright_uid) AS kyc_passed,
           COUNT(DISTINCT CASE WHEN e.first_enrolled_on IS NOT NULL THEN us.bright_uid END) AS enrolled_post_kyc
    FROM iceberg_db.uks__user_status__entity us
    LEFT JOIN iceberg_db.meta_cube__user_current_state e ON us.bright_uid = e.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_a'
      AND us.status = 'PASSED'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day

    UNION ALL

    -- UKS-B
    SELECT 'UKS-B' AS arm,
           COUNT(DISTINCT us.bright_uid) AS kyc_passed,
           COUNT(DISTINCT CASE WHEN e.first_enrolled_on IS NOT NULL THEN us.bright_uid END) AS enrolled_post_kyc
    FROM iceberg_db.uks__user_status__entity us
    LEFT JOIN iceberg_db.meta_cube__user_current_state e ON us.bright_uid = e.bright_uid
    WHERE us.flow_graph_name = 'dm_experiment_flow_b'
      AND us.status = 'PASSED'
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
) t
ORDER BY CASE arm WHEN 'Existing' THEN 1 WHEN 'UKS-A' THEN 2 WHEN 'UKS-B' THEN 3 END;


-- ============================================================================
-- R01–R10: Integrity Violations (must be 0 for UKS arms)
-- ============================================================================
-- R01: NAS classification null when LN fails
-- R02: User routed to undefined path
-- R03: Persona IDV skipped
-- R04: PA flag affected KYC status
-- R05: additional_review_required used
-- R06: SSN escalation > 3 retries
-- R07: SSN overwrite without audit
-- R08: kyc_source null when PASSED
-- R09: WMS Persona affects onboarding KYC
-- R10: Flow status stuck in PENDING > 24h

SELECT
    violation_code,
    violation_description,
    arm,
    violation_count,
    CASE WHEN violation_count > 0 THEN 'RED' ELSE 'GREEN' END AS status
FROM (
    -- R01: LN fail without NAS classification
    SELECT 'R01' AS violation_code,
           'LN fail without SSN/Non-SSN classification' AS violation_description,
           CASE WHEN us.flow_graph_name = 'dm_experiment_flow_a' THEN 'UKS-A' ELSE 'UKS-B' END AS arm,
           COUNT(*) AS violation_count
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name IN ('dm_experiment_flow_a', 'dm_experiment_flow_b')
      AND fl.step_name = 'lexisnexis'
      AND fl.status LIKE 'FAIL%'
      AND fl.status NOT IN ('FAIL_SSN', 'FAIL_NON_SSN', 'FAIL_HARD_BLOCK')
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY us.flow_graph_name

    UNION ALL

    -- R06: SSN escalation > 3 retries
    SELECT 'R06' AS violation_code,
           'SSN escalation exceeded 3 retry attempts' AS violation_description,
           CASE WHEN us.flow_graph_name = 'dm_experiment_flow_a' THEN 'UKS-A' ELSE 'UKS-B' END AS arm,
           COUNT(DISTINCT fl.bright_uid) AS violation_count
    FROM iceberg_db.uks__flow_log__entity fl
    JOIN iceberg_db.uks__user_status__entity us
      ON fl.flow_id = us.flow_id AND fl.bright_uid = us.bright_uid
    WHERE us.flow_graph_name IN ('dm_experiment_flow_a', 'dm_experiment_flow_b')
      AND fl.step_name = 'idology'
      AND fl.step_attempt > 3
      AND us.created_at >= CAST({{from}} AS timestamp)
      AND us.created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY us.flow_graph_name

    UNION ALL

    -- R10: PENDING > 24 hours
    SELECT 'R10' AS violation_code,
           'Flow stuck in PENDING > 24 hours' AS violation_description,
           CASE WHEN flow_graph_name = 'dm_experiment_flow_a' THEN 'UKS-A' ELSE 'UKS-B' END AS arm,
           COUNT(DISTINCT bright_uid) AS violation_count
    FROM iceberg_db.uks__user_status__entity
    WHERE flow_graph_name IN ('dm_experiment_flow_a', 'dm_experiment_flow_b')
      AND status IN ('PENDING', 'ERROR')
      AND DATE_DIFF('hour', created_at, NOW()) > 24
      AND created_at >= CAST({{from}} AS timestamp)
      AND created_at < CAST({{to}} AS timestamp) + interval '1' day
    GROUP BY flow_graph_name
) t
ORDER BY violation_code, arm;
