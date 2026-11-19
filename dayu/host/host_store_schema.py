"""HostStore v3 静态 SQLite 结构、旧库目录识别及暂存库初始化。"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from enum import StrEnum

HOST_STORE_USER_VERSION = 3
_LEGACY_USER_VERSION = 0
_CATALOG_SQL = "SELECT type, name, tbl_name, sql FROM main.sqlite_schema ORDER BY type, name"
_V3_CATALOG_SHA256 = "b7f5cb376bf3a3aab0b6395fbfeeed85437c79a95254ca7c46ff7364060ca626"
_ZERO_SHA256 = "0" * 64
_SEED_WRITER_ROW = (
    1, 0, bytes(16), 0, 0, _ZERO_SHA256, _ZERO_SHA256, 0, None, None, None,
    1, 1, 0, 0, 0, _ZERO_SHA256, _ZERO_SHA256, "OPEN",
)
_PREDECESSOR_EMPTY_HEADER = "HOST_STORE_NONZERO_EMPTY_HEADER_PREDECESSOR_UNSUPPORTED"
_MIGRATION_CONFLICT = "HOST_STORE_MIGRATION_CONFLICT"
_SEED_DRIFT = "HOST_STORE_V3_SEED_DRIFT"
_STAGING_TRANSACTION_REQUIRED = "HOST_STORE_V3_STAGING_TRANSACTION_REQUIRED"

# 来自 F0 设计 §6.4。前五张表使用重建后的名字。
# escrow 的摘要对和恢复租约显式要求所有非空成员，避免 SQLite CHECK 接受 NULL。
_HOST_STORE_V3_LEGACY_TABLES_DDL = r"""
CREATE TABLE "sessions" (
    session_id TEXT PRIMARY KEY CHECK (typeof(session_id)='text'),
    source TEXT NOT NULL CHECK (typeof(source)='text'),
    state TEXT NOT NULL DEFAULT 'active' CHECK (typeof(state)='text'),
    scene_name TEXT CHECK (scene_name IS NULL OR typeof(scene_name)='text'),
    created_at TEXT NOT NULL CHECK (typeof(created_at)='text'),
    last_activity_at TEXT NOT NULL CHECK (typeof(last_activity_at)='text'),
    metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (typeof(metadata_json)='text'),
    session_incarnation INTEGER NOT NULL DEFAULT 1 CHECK (typeof(session_incarnation)='integer' AND session_incarnation > 0),
    row_version INTEGER NOT NULL DEFAULT 0 CHECK (typeof(row_version)='integer' AND row_version >= 0),
    clear_request_id TEXT CHECK (clear_request_id IS NULL OR (typeof(clear_request_id)='text' AND length(CAST(clear_request_id AS BLOB)) BETWEEN 1 AND 128)),
    clear_status_token_id BLOB CHECK (clear_status_token_id IS NULL OR (typeof(clear_status_token_id)='blob' AND length(clear_status_token_id)=32)),
    clear_status_token_sha256 TEXT CHECK (clear_status_token_sha256 IS NULL OR (typeof(clear_status_token_sha256)='text' AND length(clear_status_token_sha256)=64 AND clear_status_token_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_status_token_retention_expires_at_utc_us INTEGER CHECK (clear_status_token_retention_expires_at_utc_us IS NULL OR (typeof(clear_status_token_retention_expires_at_utc_us)='integer' AND clear_status_token_retention_expires_at_utc_us BETWEEN 1 AND 253404892799999999)),
    clear_generation INTEGER CHECK (clear_generation IS NULL OR (typeof(clear_generation)='integer' AND clear_generation > 0)),
    clear_authority_mode TEXT CHECK (clear_authority_mode IS NULL OR clear_authority_mode IN ('ONLINE_PRESENT','REPLACEMENT_PRESENT_OR_ABSENT','MAINTENANCE_PRESENT_OR_ABSENT')),
    clear_purpose TEXT CHECK (clear_purpose IS NULL OR clear_purpose IN ('SESSION_CANCEL','HISTORY_CLEAR','INTERACTIVE_NEW_SESSION','WECHAT_UNINSTALL')),
    clear_peer_class TEXT CHECK (clear_peer_class IS NULL OR clear_peer_class IN ('HOST_RUNTIME','CLI','WECHAT_SERVICE_MANAGER')),
    clear_capability TEXT CHECK (clear_capability IS NULL OR clear_capability IN ('SESSION_CLOSE_AND_PURGE','SESSION_HISTORY_CLEAR','SESSION_REBIND_PURGE','SESSION_UNINSTALL_PURGE')),
    clear_precondition_sha256 TEXT CHECK (clear_precondition_sha256 IS NULL OR (typeof(clear_precondition_sha256)='text' AND length(clear_precondition_sha256)=64 AND clear_precondition_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_authority_sha256 TEXT CHECK (clear_authority_sha256 IS NULL OR (typeof(clear_authority_sha256)='text' AND length(clear_authority_sha256)=64 AND clear_authority_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_original_caller_instance_id BLOB CHECK (clear_original_caller_instance_id IS NULL OR (typeof(clear_original_caller_instance_id)='blob' AND length(clear_original_caller_instance_id)=16)),
    clear_original_connection_generation INTEGER CHECK (clear_original_connection_generation IS NULL OR (typeof(clear_original_connection_generation)='integer' AND clear_original_connection_generation > 0)),
    clear_original_connection_state TEXT CHECK (clear_original_connection_state IS NULL OR clear_original_connection_state IN ('LIVE','DISCONNECTED')),
    clear_recovery_enqueue_generation INTEGER CHECK (clear_recovery_enqueue_generation IS NULL OR (typeof(clear_recovery_enqueue_generation)='integer' AND clear_recovery_enqueue_generation IN (0,1))),
    clear_connection_death_reason TEXT CHECK (clear_connection_death_reason IS NULL OR clear_connection_death_reason IN ('TRANSPORT_CLOSED','FATAL_CHANNEL','CHECKIN_REVOKED','BROKER_BOOT_REPLACED')),
    clear_connection_death_sha256 TEXT CHECK (clear_connection_death_sha256 IS NULL OR (typeof(clear_connection_death_sha256)='text' AND length(clear_connection_death_sha256)=64 AND clear_connection_death_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_active_run_member_count INTEGER CHECK (clear_active_run_member_count IS NULL OR (typeof(clear_active_run_member_count)='integer' AND clear_active_run_member_count BETWEEN 0 AND 156)),
    clear_active_run_members_bytes BLOB CHECK (clear_active_run_members_bytes IS NULL OR (typeof(clear_active_run_members_bytes)='blob' AND length(clear_active_run_members_bytes) BETWEEN 1 AND 46022)),
    clear_active_run_members_root_sha256 TEXT CHECK (clear_active_run_members_root_sha256 IS NULL OR (typeof(clear_active_run_members_root_sha256)='text' AND length(clear_active_run_members_root_sha256)=64 AND clear_active_run_members_root_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_session_close_stage TEXT NOT NULL DEFAULT 'NONE' CHECK (clear_session_close_stage IN ('NONE','PENDING','PREPARED','APPLIED','NOT_REQUIRED')),
    clear_run_drain_stage TEXT NOT NULL DEFAULT 'NONE' CHECK (clear_run_drain_stage IN ('NONE','PENDING','APPLIED','NOT_REQUIRED')),
    clear_archive_stage TEXT NOT NULL DEFAULT 'NONE' CHECK (clear_archive_stage IN ('NONE','PENDING','APPLIED','NOT_REQUIRED')),
    clear_sweep_stage TEXT NOT NULL DEFAULT 'NONE' CHECK (clear_sweep_stage IN ('NONE','PENDING','APPLIED','NOT_REQUIRED')),
    clear_replay_stage TEXT NOT NULL DEFAULT 'NONE' CHECK (clear_replay_stage IN ('NONE','PENDING','APPLIED','NOT_REQUIRED')),
    clear_close_barrier_id BLOB CHECK (clear_close_barrier_id IS NULL OR (typeof(clear_close_barrier_id)='blob' AND length(clear_close_barrier_id)=16)),
    clear_session_close_prepare_root_sha256 TEXT CHECK (clear_session_close_prepare_root_sha256 IS NULL OR (typeof(clear_session_close_prepare_root_sha256)='text' AND length(clear_session_close_prepare_root_sha256)=64 AND clear_session_close_prepare_root_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_session_close_root_sha256 TEXT CHECK (clear_session_close_root_sha256 IS NULL OR (typeof(clear_session_close_root_sha256)='text' AND length(clear_session_close_root_sha256)=64 AND clear_session_close_root_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_snapshot_locator TEXT CHECK (clear_snapshot_locator IS NULL OR (typeof(clear_snapshot_locator)='text' AND length(CAST(clear_snapshot_locator AS BLOB)) BETWEEN 1 AND 1024)),
    clear_snapshot_sha256 TEXT CHECK (clear_snapshot_sha256 IS NULL OR (typeof(clear_snapshot_sha256)='text' AND length(clear_snapshot_sha256)=64 AND clear_snapshot_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_run_drain_root_sha256 TEXT CHECK (clear_run_drain_root_sha256 IS NULL OR (typeof(clear_run_drain_root_sha256)='text' AND length(clear_run_drain_root_sha256)=64 AND clear_run_drain_root_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_cancelled_run_count INTEGER CHECK (clear_cancelled_run_count IS NULL OR (typeof(clear_cancelled_run_count)='integer' AND clear_cancelled_run_count >= 0)),
    clear_cancelled_run_manifest_root_sha256 TEXT CHECK (clear_cancelled_run_manifest_root_sha256 IS NULL OR (typeof(clear_cancelled_run_manifest_root_sha256)='text' AND length(clear_cancelled_run_manifest_root_sha256)=64 AND clear_cancelled_run_manifest_root_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_archive_prior_root_sha256 TEXT CHECK (clear_archive_prior_root_sha256 IS NULL OR (typeof(clear_archive_prior_root_sha256)='text' AND length(clear_archive_prior_root_sha256)=64 AND clear_archive_prior_root_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_archive_root_sha256 TEXT CHECK (clear_archive_root_sha256 IS NULL OR (typeof(clear_archive_root_sha256)='text' AND length(clear_archive_root_sha256)=64 AND clear_archive_root_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_archive_receipt_id TEXT CHECK (clear_archive_receipt_id IS NULL OR (typeof(clear_archive_receipt_id)='text' AND length(CAST(clear_archive_receipt_id AS BLOB)) BETWEEN 1 AND 128)),
    clear_archive_receipt_version INTEGER CHECK (clear_archive_receipt_version IS NULL OR (typeof(clear_archive_receipt_version)='integer' AND clear_archive_receipt_version=1)),
    clear_archive_revision_before TEXT CHECK (clear_archive_revision_before IS NULL OR (typeof(clear_archive_revision_before)='text' AND length(clear_archive_revision_before)=32 AND clear_archive_revision_before NOT GLOB '*[^0-9a-f]*')),
    clear_archive_revision_after TEXT CHECK (clear_archive_revision_after IS NULL OR (typeof(clear_archive_revision_after)='text' AND length(clear_archive_revision_after)=32 AND clear_archive_revision_after NOT GLOB '*[^0-9a-f]*')),
    clear_archive_receipt_sha256 TEXT CHECK (clear_archive_receipt_sha256 IS NULL OR (typeof(clear_archive_receipt_sha256)='text' AND length(clear_archive_receipt_sha256)=64 AND clear_archive_receipt_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_archive_full_file_sha256 TEXT CHECK (clear_archive_full_file_sha256 IS NULL OR (typeof(clear_archive_full_file_sha256)='text' AND length(clear_archive_full_file_sha256)=64 AND clear_archive_full_file_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_sweep_root_sha256 TEXT CHECK (clear_sweep_root_sha256 IS NULL OR (typeof(clear_sweep_root_sha256)='text' AND length(clear_sweep_root_sha256)=64 AND clear_sweep_root_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_replay_root_sha256 TEXT CHECK (clear_replay_root_sha256 IS NULL OR (typeof(clear_replay_root_sha256)='text' AND length(clear_replay_root_sha256)=64 AND clear_replay_root_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_recovery_lease_id BLOB CHECK (clear_recovery_lease_id IS NULL OR (typeof(clear_recovery_lease_id)='blob' AND length(clear_recovery_lease_id)=16)),
    clear_recovery_fence INTEGER CHECK (clear_recovery_fence IS NULL OR (typeof(clear_recovery_fence)='integer' AND clear_recovery_fence > 0)),
    clear_recovery_owner_build_sha256 TEXT CHECK (clear_recovery_owner_build_sha256 IS NULL OR (typeof(clear_recovery_owner_build_sha256)='text' AND length(clear_recovery_owner_build_sha256)=64 AND clear_recovery_owner_build_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_recovery_expires_at_utc_us INTEGER CHECK (clear_recovery_expires_at_utc_us IS NULL OR (typeof(clear_recovery_expires_at_utc_us)='integer' AND clear_recovery_expires_at_utc_us BETWEEN 1 AND 253402300799999999)),
    clear_failure_code TEXT CHECK (clear_failure_code IS NULL OR (typeof(clear_failure_code)='text' AND length(CAST(clear_failure_code AS BLOB)) BETWEEN 1 AND 96)),
    clear_failure_digest_sha256 TEXT CHECK (clear_failure_digest_sha256 IS NULL OR (typeof(clear_failure_digest_sha256)='text' AND length(clear_failure_digest_sha256)=64 AND clear_failure_digest_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_failed_stage TEXT CHECK (clear_failed_stage IS NULL OR clear_failed_stage IN ('CONNECTION_DEAD','RECOVERY_LEASE','SESSION_CLOSE_PREPARE','SESSION_CLOSE_FINALIZE','RUN_CANCEL_DRAIN','ARCHIVE','SWEEP','REPLAY','COMPLETE')),
    clear_failure_receipt_ordinal INTEGER CHECK (clear_failure_receipt_ordinal IS NULL OR (typeof(clear_failure_receipt_ordinal)='integer' AND clear_failure_receipt_ordinal > 0)),
    clear_failure_receipt_identity_sha256 TEXT CHECK (clear_failure_receipt_identity_sha256 IS NULL OR (typeof(clear_failure_receipt_identity_sha256)='text' AND length(clear_failure_receipt_identity_sha256)=64 AND clear_failure_receipt_identity_sha256 NOT GLOB '*[^0-9a-f]*')),
    clear_failed_at_utc_us INTEGER CHECK (clear_failed_at_utc_us IS NULL OR (typeof(clear_failed_at_utc_us)='integer' AND clear_failed_at_utc_us BETWEEN 1 AND 253402300799999999)),
    clear_intent_state TEXT NOT NULL DEFAULT 'NONE' CHECK (clear_intent_state IN ('NONE','ACTIVE','FAILED_RECOVERABLE','COMPLETE')),
    CHECK (
      (clear_intent_state='NONE' AND clear_request_id IS NULL AND clear_status_token_id IS NULL AND clear_status_token_sha256 IS NULL AND clear_status_token_retention_expires_at_utc_us IS NULL AND clear_generation IS NULL AND clear_authority_mode IS NULL AND clear_purpose IS NULL AND clear_peer_class IS NULL AND clear_capability IS NULL AND clear_precondition_sha256 IS NULL AND clear_authority_sha256 IS NULL AND clear_original_caller_instance_id IS NULL AND clear_original_connection_generation IS NULL AND clear_original_connection_state IS NULL AND clear_recovery_enqueue_generation IS NULL AND clear_connection_death_reason IS NULL AND clear_connection_death_sha256 IS NULL AND clear_active_run_member_count IS NULL AND clear_active_run_members_bytes IS NULL AND clear_active_run_members_root_sha256 IS NULL AND clear_session_close_stage='NONE' AND clear_run_drain_stage='NONE' AND clear_archive_stage='NONE' AND clear_sweep_stage='NONE' AND clear_replay_stage='NONE' AND clear_close_barrier_id IS NULL AND clear_session_close_prepare_root_sha256 IS NULL AND clear_session_close_root_sha256 IS NULL AND clear_snapshot_locator IS NULL AND clear_snapshot_sha256 IS NULL AND clear_run_drain_root_sha256 IS NULL AND clear_cancelled_run_count IS NULL AND clear_cancelled_run_manifest_root_sha256 IS NULL AND clear_archive_prior_root_sha256 IS NULL AND clear_archive_root_sha256 IS NULL AND clear_archive_receipt_id IS NULL AND clear_archive_receipt_version IS NULL AND clear_archive_revision_before IS NULL AND clear_archive_revision_after IS NULL AND clear_archive_receipt_sha256 IS NULL AND clear_archive_full_file_sha256 IS NULL AND clear_sweep_root_sha256 IS NULL AND clear_replay_root_sha256 IS NULL AND clear_recovery_lease_id IS NULL AND clear_recovery_fence IS NULL AND clear_recovery_owner_build_sha256 IS NULL AND clear_recovery_expires_at_utc_us IS NULL AND clear_failure_code IS NULL AND clear_failure_digest_sha256 IS NULL AND clear_failed_stage IS NULL AND clear_failure_receipt_ordinal IS NULL AND clear_failure_receipt_identity_sha256 IS NULL AND clear_failed_at_utc_us IS NULL) OR
      (clear_intent_state IN ('ACTIVE','FAILED_RECOVERABLE','COMPLETE') AND clear_request_id IS NOT NULL AND clear_status_token_id IS NOT NULL AND clear_status_token_sha256 IS NOT NULL AND ((clear_intent_state IN ('ACTIVE','FAILED_RECOVERABLE') AND clear_status_token_retention_expires_at_utc_us IS NULL) OR (clear_intent_state='COMPLETE' AND clear_status_token_retention_expires_at_utc_us IS NOT NULL)) AND clear_generation IS NOT NULL AND clear_authority_mode IS NOT NULL AND clear_purpose IS NOT NULL AND clear_peer_class IS NOT NULL AND clear_capability IS NOT NULL AND clear_precondition_sha256 IS NOT NULL AND clear_authority_sha256 IS NOT NULL AND clear_original_caller_instance_id IS NOT NULL AND clear_original_connection_generation IS NOT NULL AND clear_session_close_stage <> 'NONE' AND clear_run_drain_stage <> 'NONE' AND clear_archive_stage <> 'NONE' AND clear_sweep_stage <> 'NONE' AND clear_replay_stage <> 'NONE' AND
       (clear_session_close_stage IN ('PREPARED','APPLIED'))=(clear_close_barrier_id IS NOT NULL AND clear_session_close_prepare_root_sha256 IS NOT NULL) AND
       (clear_session_close_stage='APPLIED')=(clear_session_close_root_sha256 IS NOT NULL AND clear_snapshot_locator IS NOT NULL AND clear_snapshot_sha256 IS NOT NULL) AND
       (clear_run_drain_stage='APPLIED')=(clear_run_drain_root_sha256 IS NOT NULL AND clear_cancelled_run_count IS NOT NULL AND clear_cancelled_run_manifest_root_sha256 IS NOT NULL) AND
       (clear_archive_stage='APPLIED')=(clear_archive_prior_root_sha256 IS NOT NULL AND clear_archive_root_sha256 IS NOT NULL AND clear_archive_prior_root_sha256<>clear_archive_root_sha256 AND clear_archive_receipt_id IS NOT NULL AND clear_archive_receipt_version=1 AND clear_archive_revision_after IS NOT NULL AND (clear_archive_revision_before IS NULL OR clear_archive_revision_before<>clear_archive_revision_after) AND clear_archive_receipt_sha256 IS NOT NULL AND clear_archive_full_file_sha256 IS NOT NULL) AND (clear_sweep_stage='APPLIED')=(clear_sweep_root_sha256 IS NOT NULL) AND (clear_replay_stage='APPLIED')=(clear_replay_root_sha256 IS NOT NULL) AND
       ((clear_original_connection_state='LIVE' AND clear_recovery_enqueue_generation=0 AND clear_connection_death_reason IS NULL AND clear_connection_death_sha256 IS NULL) OR (clear_original_connection_state='DISCONNECTED' AND clear_recovery_enqueue_generation=1 AND clear_connection_death_reason IS NOT NULL AND clear_connection_death_sha256 IS NOT NULL)) AND
       ((clear_recovery_lease_id IS NULL AND clear_recovery_fence IS NULL AND clear_recovery_owner_build_sha256 IS NULL AND clear_recovery_expires_at_utc_us IS NULL) OR (clear_original_connection_state='DISCONNECTED' AND clear_recovery_lease_id IS NOT NULL AND clear_recovery_fence IS NOT NULL AND clear_recovery_owner_build_sha256 IS NOT NULL AND clear_recovery_expires_at_utc_us IS NOT NULL)) AND
       ((clear_purpose='SESSION_CANCEL' AND clear_active_run_member_count IS NOT NULL AND clear_active_run_members_bytes IS NOT NULL AND clear_active_run_members_root_sha256 IS NOT NULL) OR (clear_purpose<>'SESSION_CANCEL' AND clear_active_run_member_count IS NULL AND clear_active_run_members_bytes IS NULL AND clear_active_run_members_root_sha256 IS NULL)) AND
       (clear_purpose <> 'SESSION_CANCEL' OR (((state='closing')=(clear_session_close_stage='PENDING')) AND ((state='closed')=(clear_session_close_stage IN ('PREPARED','APPLIED'))) AND clear_run_drain_stage IN ('PENDING','APPLIED'))) AND
       (clear_purpose = 'SESSION_CANCEL' OR (clear_session_close_stage='NOT_REQUIRED' AND clear_run_drain_stage='NOT_REQUIRED')) AND
       ((clear_intent_state='FAILED_RECOVERABLE' AND clear_failure_code IS NOT NULL AND clear_failure_digest_sha256 IS NOT NULL AND clear_failed_stage IS NOT NULL AND clear_failure_receipt_ordinal IS NOT NULL AND clear_failure_receipt_identity_sha256 IS NOT NULL AND clear_failed_at_utc_us IS NOT NULL) OR (clear_intent_state IN ('ACTIVE','COMPLETE') AND clear_failure_code IS NULL AND clear_failure_digest_sha256 IS NULL AND clear_failed_stage IS NULL AND clear_failure_receipt_ordinal IS NULL AND clear_failure_receipt_identity_sha256 IS NULL AND clear_failed_at_utc_us IS NULL)) AND
       (clear_intent_state <> 'COMPLETE' OR (clear_recovery_lease_id IS NULL AND clear_session_close_stage IN ('APPLIED','NOT_REQUIRED') AND clear_run_drain_stage IN ('APPLIED','NOT_REQUIRED') AND clear_archive_stage IN ('APPLIED','NOT_REQUIRED') AND clear_sweep_stage IN ('APPLIED','NOT_REQUIRED') AND clear_replay_stage IN ('APPLIED','NOT_REQUIRED')))))
);
CREATE UNIQUE INDEX uq_sessions_clear_status_token
    ON "sessions"(clear_status_token_id)
    WHERE clear_status_token_id IS NOT NULL;
CREATE UNIQUE INDEX uq_sessions_clear_failure_identity
    ON "sessions"(clear_failure_receipt_ordinal,clear_failure_receipt_identity_sha256)
    WHERE clear_failure_receipt_ordinal IS NOT NULL;

CREATE TABLE "runs" (
    run_id TEXT PRIMARY KEY CHECK (typeof(run_id)='text'),
    session_id TEXT CHECK (session_id IS NULL OR typeof(session_id)='text'),
    service_type TEXT NOT NULL CHECK (typeof(service_type)='text'),
    scene_name TEXT CHECK (scene_name IS NULL OR typeof(scene_name)='text'),
    state TEXT NOT NULL DEFAULT 'created' CHECK (typeof(state)='text'),
    created_at TEXT NOT NULL CHECK (typeof(created_at)='text'),
    started_at TEXT CHECK (started_at IS NULL OR typeof(started_at)='text'),
    completed_at TEXT CHECK (completed_at IS NULL OR typeof(completed_at)='text'),
    error_summary TEXT CHECK (error_summary IS NULL OR typeof(error_summary)='text'),
    cancel_requested_at TEXT CHECK (cancel_requested_at IS NULL OR typeof(cancel_requested_at)='text'),
    cancel_requested_reason TEXT CHECK (cancel_requested_reason IS NULL OR typeof(cancel_requested_reason)='text'),
    first_cancel_request_id TEXT CHECK (first_cancel_request_id IS NULL OR (typeof(first_cancel_request_id)='text' AND length(CAST(first_cancel_request_id AS BLOB)) BETWEEN 1 AND 128)),
    cancel_request_lineage TEXT NOT NULL DEFAULT 'NONE' CHECK (cancel_request_lineage IN ('NONE','V1','LEGACY_TERMINAL')),
    cancel_reason TEXT CHECK (cancel_reason IS NULL OR typeof(cancel_reason)='text'),
    owner_pid INTEGER NOT NULL CHECK (typeof(owner_pid)='integer'),
    owner_process_start_time REAL CHECK (owner_process_start_time IS NULL OR typeof(owner_process_start_time)='real'),
    owner_boot_id TEXT CHECK (owner_boot_id IS NULL OR typeof(owner_boot_id)='text'),
    metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (typeof(metadata_json)='text'),
    row_version INTEGER NOT NULL DEFAULT 0 CHECK (typeof(row_version)='integer' AND row_version >= 0),
    run_visibility TEXT NOT NULL DEFAULT 'ORDINARY' CHECK (
        typeof(run_visibility)='text' AND run_visibility IN ('ORDINARY','PREPARATION','OUTCOME_VISIBLE')
    ),
    CHECK (run_visibility='ORDINARY' OR
           (run_visibility='PREPARATION' AND state='created' AND row_version=0) OR
           (run_visibility='OUTCOME_VISIBLE' AND state<>'created' AND row_version>0)),
    CHECK ((cancel_request_lineage='NONE' AND cancel_requested_at IS NULL AND cancel_requested_reason IS NULL AND first_cancel_request_id IS NULL) OR
           (cancel_request_lineage='V1' AND cancel_requested_at IS NOT NULL AND cancel_requested_reason IS NOT NULL AND first_cancel_request_id IS NOT NULL) OR
           (cancel_request_lineage='LEGACY_TERMINAL' AND cancel_requested_at IS NOT NULL AND cancel_requested_reason IS NOT NULL AND first_cancel_request_id IS NULL AND state IN ('succeeded','failed','cancelled','unsettled')))
);

CREATE TABLE "pending_conversation_turns" (
    pending_turn_id TEXT PRIMARY KEY CHECK (typeof(pending_turn_id)='text'),
    session_id TEXT NOT NULL CHECK (typeof(session_id)='text'),
    scene_name TEXT NOT NULL CHECK (typeof(scene_name)='text'),
    user_text TEXT NOT NULL CHECK (typeof(user_text)='text'),
    source_run_id TEXT NOT NULL CHECK (typeof(source_run_id)='text'),
    created_at TEXT NOT NULL CHECK (typeof(created_at)='text'),
    updated_at TEXT NOT NULL CHECK (typeof(updated_at)='text'),
    resumable INTEGER NOT NULL CHECK (typeof(resumable)='integer'),
    state TEXT NOT NULL CHECK (typeof(state)='text'),
    resume_source_json TEXT NOT NULL DEFAULT '' CHECK (typeof(resume_source_json)='text'),
    resume_attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (typeof(resume_attempt_count)='integer'),
    last_resume_error_message TEXT CHECK (last_resume_error_message IS NULL OR typeof(last_resume_error_message)='text'),
    pre_resume_state TEXT CHECK (pre_resume_state IS NULL OR typeof(pre_resume_state)='text'),
    resume_lease_id TEXT CHECK (resume_lease_id IS NULL OR typeof(resume_lease_id)='text'),
    metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (typeof(metadata_json)='text')
);

CREATE TABLE "reply_outbox" (
    delivery_id TEXT PRIMARY KEY CHECK (typeof(delivery_id)='text'),
    delivery_key TEXT NOT NULL UNIQUE CHECK (typeof(delivery_key)='text'),
    session_id TEXT NOT NULL CHECK (typeof(session_id)='text'),
    scene_name TEXT NOT NULL CHECK (typeof(scene_name)='text'),
    source_run_id TEXT NOT NULL CHECK (typeof(source_run_id)='text'),
    reply_content TEXT NOT NULL CHECK (typeof(reply_content)='text'),
    state TEXT NOT NULL CHECK (typeof(state)='text'),
    delivery_attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (typeof(delivery_attempt_count)='integer'),
    last_error_message TEXT CHECK (last_error_message IS NULL OR typeof(last_error_message)='text'),
    created_at TEXT NOT NULL CHECK (typeof(created_at)='text'),
    updated_at TEXT NOT NULL CHECK (typeof(updated_at)='text'),
    metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (typeof(metadata_json)='text'),
    lease_id TEXT CHECK (lease_id IS NULL OR typeof(lease_id)='text')
);

CREATE TABLE "permits" (
    permit_id TEXT PRIMARY KEY CHECK (typeof(permit_id)='text'),
    lane TEXT NOT NULL CHECK (typeof(lane)='text'),
    owner_pid INTEGER NOT NULL CHECK (typeof(owner_pid)='integer'),
    owner_process_start_time REAL CHECK (owner_process_start_time IS NULL OR typeof(owner_process_start_time)='real'),
    owner_boot_id TEXT CHECK (owner_boot_id IS NULL OR typeof(owner_boot_id)='text'),
    acquired_at TEXT NOT NULL CHECK (typeof(acquired_at)='text')
);

"""

_HOST_STORE_V3_FINAL_DDL = r"""
CREATE INDEX idx_runs_session ON runs(session_id);
CREATE INDEX idx_runs_state ON runs(state);
CREATE UNIQUE INDEX idx_runs_first_cancel_request
    ON runs(run_id,first_cancel_request_id,row_version)
    WHERE first_cancel_request_id IS NOT NULL;
CREATE UNIQUE INDEX idx_pending_turns_session_scene ON pending_conversation_turns(session_id,scene_name);
CREATE INDEX idx_pending_turns_scene_state ON pending_conversation_turns(scene_name,state,updated_at);
CREATE INDEX idx_pending_turns_source_run ON pending_conversation_turns(source_run_id);
CREATE INDEX idx_reply_outbox_session_scene ON reply_outbox(session_id,scene_name);
CREATE INDEX idx_reply_outbox_state_updated ON reply_outbox(state,updated_at);
CREATE INDEX idx_reply_outbox_source_run ON reply_outbox(source_run_id);
CREATE INDEX idx_permits_lane ON permits(lane);

CREATE TABLE run_outcome_escrows (
    run_id TEXT NOT NULL PRIMARY KEY,
    tenant_id BLOB NOT NULL CHECK (length(tenant_id) = 16),
    job_run_id BLOB NOT NULL CHECK (length(job_run_id) = 16),
    correlation_id BLOB NOT NULL CHECK (length(correlation_id) = 16),
    original_invocation_attempt_id BLOB NOT NULL CHECK (length(original_invocation_attempt_id) = 16),
    send_authority_id BLOB NOT NULL CHECK (length(send_authority_id) = 16),
    send_authority_fence INTEGER NOT NULL CHECK (send_authority_fence > 0),
    send_authority_expires_at_utc_us INTEGER NOT NULL CHECK (
        send_authority_expires_at_utc_us BETWEEN 0 AND 253402300799999999
    ),
    start_dispatch_version INTEGER NOT NULL CHECK (start_dispatch_version >= 0),
    sink_key_sha256 TEXT NOT NULL UNIQUE CHECK (
        length(sink_key_sha256) = 64 AND sink_key_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    binding_fingerprint TEXT NOT NULL CHECK (
        length(binding_fingerprint) = 64 AND binding_fingerprint NOT GLOB '*[^0-9a-f]*'
    ),
    authority_fingerprint TEXT NOT NULL CHECK (
        length(authority_fingerprint) = 64 AND authority_fingerprint NOT GLOB '*[^0-9a-f]*'
    ),
    provider_receipt_manifest_root_sha256 TEXT CHECK (
        provider_receipt_manifest_root_sha256 IS NULL OR
        (length(provider_receipt_manifest_root_sha256) = 64 AND
         provider_receipt_manifest_root_sha256 NOT GLOB '*[^0-9a-f]*')
    ),
    state TEXT NOT NULL CHECK (state IN (
        'RUNTIME_SLOT_RESERVED_NO_IO','SEND_INTENT_COMMITTED','COLLECTING',
        'RESULT_ESCROWED','OUTCOME_PENDING_COMMIT','SINK_COMMITTING',
        'SINK_COMMITTED','HOST_FAILED','HOST_CANCELLED','HOST_UNSETTLED',
        'INTEGRITY_QUARANTINED'
    )),
    envelope_bytes BLOB,
    envelope_sha256 TEXT,
    sink_receipt_bytes BLOB,
    sink_receipt_sha256 TEXT,
    recovery_owner_id BLOB,
    recovery_fence INTEGER,
    recovery_lease_until_utc_us INTEGER CHECK (
        recovery_lease_until_utc_us IS NULL OR
        recovery_lease_until_utc_us BETWEEN 0 AND 253402300799999999
    ),
    version INTEGER NOT NULL CHECK (version >= 0),
    created_at_utc_us INTEGER NOT NULL CHECK (created_at_utc_us BETWEEN 0 AND 253402300799999999),
    updated_at_utc_us INTEGER NOT NULL CHECK (updated_at_utc_us BETWEEN 0 AND 253402300799999999),
    UNIQUE (tenant_id, job_run_id, correlation_id, run_id,
            original_invocation_attempt_id, send_authority_id,
            send_authority_fence, send_authority_expires_at_utc_us,
            start_dispatch_version, sink_key_sha256,
            binding_fingerprint, authority_fingerprint),
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE RESTRICT,
    CHECK ((envelope_bytes IS NULL AND envelope_sha256 IS NULL) OR
           (envelope_bytes IS NOT NULL AND envelope_sha256 IS NOT NULL AND
            length(envelope_bytes) BETWEEN 1 AND 131072 AND
            length(envelope_sha256) = 64 AND envelope_sha256 NOT GLOB '*[^0-9a-f]*')),
    CHECK ((sink_receipt_bytes IS NULL AND sink_receipt_sha256 IS NULL) OR
           (sink_receipt_bytes IS NOT NULL AND sink_receipt_sha256 IS NOT NULL AND
            length(sink_receipt_bytes) BETWEEN 1 AND 16384 AND
            length(sink_receipt_sha256) = 64 AND sink_receipt_sha256 NOT GLOB '*[^0-9a-f]*')),
    CHECK ((recovery_owner_id IS NULL AND recovery_fence IS NULL AND recovery_lease_until_utc_us IS NULL) OR
           (recovery_owner_id IS NOT NULL AND recovery_fence IS NOT NULL AND
            recovery_fence > 0 AND recovery_lease_until_utc_us IS NOT NULL)),
    CHECK (state NOT IN ('RESULT_ESCROWED','OUTCOME_PENDING_COMMIT','SINK_COMMITTING','SINK_COMMITTED',
                         'HOST_FAILED','HOST_CANCELLED','HOST_UNSETTLED')
           OR envelope_bytes IS NOT NULL),
    CHECK (state NOT IN ('RESULT_ESCROWED','OUTCOME_PENDING_COMMIT','SINK_COMMITTING','SINK_COMMITTED',
                         'HOST_FAILED','HOST_CANCELLED','HOST_UNSETTLED')
           OR provider_receipt_manifest_root_sha256 IS NOT NULL),
    CHECK ((state = 'SINK_COMMITTED' AND sink_receipt_bytes IS NOT NULL) OR
           (state <> 'SINK_COMMITTED' AND sink_receipt_bytes IS NULL)),
    CHECK (typeof(run_id)='text' AND typeof(tenant_id)='blob' AND typeof(job_run_id)='blob' AND
           typeof(correlation_id)='blob' AND typeof(original_invocation_attempt_id)='blob' AND
           typeof(send_authority_id)='blob' AND typeof(send_authority_fence)='integer' AND
           typeof(send_authority_expires_at_utc_us)='integer' AND typeof(start_dispatch_version)='integer' AND
           typeof(sink_key_sha256)='text' AND typeof(binding_fingerprint)='text' AND
           typeof(authority_fingerprint)='text' AND typeof(state)='text' AND typeof(version)='integer' AND
           typeof(created_at_utc_us)='integer' AND typeof(updated_at_utc_us)='integer'),
    CHECK ((provider_receipt_manifest_root_sha256 IS NULL AND typeof(provider_receipt_manifest_root_sha256)='null') OR typeof(provider_receipt_manifest_root_sha256)='text'),
    CHECK ((envelope_bytes IS NULL AND typeof(envelope_bytes)='null') OR typeof(envelope_bytes)='blob'),
    CHECK ((envelope_sha256 IS NULL AND typeof(envelope_sha256)='null') OR typeof(envelope_sha256)='text'),
    CHECK ((sink_receipt_bytes IS NULL AND typeof(sink_receipt_bytes)='null') OR typeof(sink_receipt_bytes)='blob'),
    CHECK ((sink_receipt_sha256 IS NULL AND typeof(sink_receipt_sha256)='null') OR typeof(sink_receipt_sha256)='text'),
    CHECK ((recovery_owner_id IS NULL AND typeof(recovery_owner_id)='null') OR
           (typeof(recovery_owner_id)='blob' AND length(recovery_owner_id)=16)),
    CHECK ((recovery_fence IS NULL AND typeof(recovery_fence)='null') OR typeof(recovery_fence)='integer'),
    CHECK ((recovery_lease_until_utc_us IS NULL AND typeof(recovery_lease_until_utc_us)='null') OR typeof(recovery_lease_until_utc_us)='integer')
);
CREATE INDEX idx_run_outcome_escrows_state_updated
    ON run_outcome_escrows(state, updated_at_utc_us);
CREATE INDEX idx_run_outcome_escrows_recovery_lease
    ON run_outcome_escrows(recovery_lease_until_utc_us, state);

CREATE TABLE run_provider_receipts (
    run_id TEXT NOT NULL,
    tenant_id BLOB NOT NULL CHECK (length(tenant_id) = 16),
    job_run_id BLOB NOT NULL CHECK (length(job_run_id) = 16),
    correlation_id BLOB NOT NULL CHECK (length(correlation_id) = 16),
    original_invocation_attempt_id BLOB NOT NULL CHECK (length(original_invocation_attempt_id) = 16),
    send_authority_id BLOB NOT NULL CHECK (length(send_authority_id) = 16),
    send_authority_fence INTEGER NOT NULL CHECK (send_authority_fence > 0),
    send_authority_expires_at_utc_us INTEGER NOT NULL CHECK (
        send_authority_expires_at_utc_us BETWEEN 0 AND 253402300799999999
    ),
    start_dispatch_version INTEGER NOT NULL CHECK (start_dispatch_version >= 0),
    sink_key_sha256 TEXT NOT NULL,
    binding_fingerprint TEXT NOT NULL,
    authority_fingerprint TEXT NOT NULL,
    request_ordinal INTEGER NOT NULL CHECK (request_ordinal = 0),
    lifecycle_ordinal INTEGER NOT NULL CHECK (lifecycle_ordinal >= 0),
    lifecycle_state TEXT NOT NULL CHECK (lifecycle_state IN (
        'SEND_INTENT','LOGICAL_PONR_CONSUMED','PROVIDER_IO_ENTERED',
        'RESPONSE','DONE','FAILED','UNKNOWN','ABORTED'
    )),
    provider_operation_identity_state TEXT NOT NULL CHECK (
        provider_operation_identity_state IN ('NOT_OBSERVED','OBSERVED','UNAVAILABLE')
    ),
    provider_operation_id TEXT,
    provider_operation_identity_sha256 TEXT NOT NULL CHECK (
        length(provider_operation_identity_sha256) = 64 AND
        provider_operation_identity_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    receipt_bytes BLOB NOT NULL CHECK (length(receipt_bytes) BETWEEN 1 AND 8192),
    receipt_sha256 TEXT NOT NULL CHECK (
        length(receipt_sha256) = 64 AND receipt_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    occurred_at_utc_us INTEGER NOT NULL CHECK (occurred_at_utc_us BETWEEN 0 AND 253402300799999999),
    PRIMARY KEY (run_id, request_ordinal, lifecycle_ordinal),
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE RESTRICT,
    FOREIGN KEY (tenant_id, job_run_id, correlation_id, run_id,
                 original_invocation_attempt_id, send_authority_id,
                 send_authority_fence, send_authority_expires_at_utc_us,
                 start_dispatch_version, sink_key_sha256,
                 binding_fingerprint, authority_fingerprint)
        REFERENCES run_outcome_escrows(
            tenant_id, job_run_id, correlation_id, run_id,
            original_invocation_attempt_id, send_authority_id,
            send_authority_fence, send_authority_expires_at_utc_us,
            start_dispatch_version, sink_key_sha256,
            binding_fingerprint, authority_fingerprint
        ) ON DELETE RESTRICT,
    CHECK (length(sink_key_sha256) = 64 AND sink_key_sha256 NOT GLOB '*[^0-9a-f]*'),
    CHECK (length(binding_fingerprint) = 64 AND binding_fingerprint NOT GLOB '*[^0-9a-f]*'),
    CHECK (length(authority_fingerprint) = 64 AND authority_fingerprint NOT GLOB '*[^0-9a-f]*'),
    CHECK (typeof(run_id)='text' AND typeof(tenant_id)='blob' AND typeof(job_run_id)='blob' AND
           typeof(correlation_id)='blob' AND typeof(original_invocation_attempt_id)='blob' AND
           typeof(send_authority_id)='blob' AND typeof(send_authority_fence)='integer' AND
           typeof(send_authority_expires_at_utc_us)='integer' AND typeof(start_dispatch_version)='integer' AND
           typeof(sink_key_sha256)='text' AND typeof(binding_fingerprint)='text' AND
           typeof(authority_fingerprint)='text' AND typeof(request_ordinal)='integer' AND
           typeof(lifecycle_ordinal)='integer' AND typeof(lifecycle_state)='text' AND
           typeof(provider_operation_identity_state)='text' AND
           typeof(provider_operation_identity_sha256)='text' AND
           typeof(receipt_bytes)='blob' AND typeof(receipt_sha256)='text' AND typeof(occurred_at_utc_us)='integer'),
    CHECK ((provider_operation_id IS NULL AND typeof(provider_operation_id)='null') OR
           (typeof(provider_operation_id)='text' AND length(CAST(provider_operation_id AS BLOB)) BETWEEN 1 AND 160 AND
            instr(provider_operation_id, char(0))=0)),
    CHECK ((lifecycle_state IN ('SEND_INTENT','LOGICAL_PONR_CONSUMED') AND
            provider_operation_identity_state='NOT_OBSERVED' AND provider_operation_id IS NULL) OR
           (lifecycle_state IN ('PROVIDER_IO_ENTERED','RESPONSE','DONE') AND
            ((provider_operation_identity_state='OBSERVED' AND provider_operation_id IS NOT NULL) OR
             (provider_operation_identity_state='UNAVAILABLE' AND provider_operation_id IS NULL))) OR
           (lifecycle_state IN ('FAILED','UNKNOWN','ABORTED') AND
            ((provider_operation_identity_state='NOT_OBSERVED' AND provider_operation_id IS NULL) OR
             (provider_operation_identity_state='OBSERVED' AND provider_operation_id IS NOT NULL) OR
             (provider_operation_identity_state='UNAVAILABLE' AND provider_operation_id IS NULL))))
) WITHOUT ROWID;
CREATE INDEX idx_run_provider_receipts_state
    ON run_provider_receipts(lifecycle_state, occurred_at_utc_us);
CREATE UNIQUE INDEX uq_rpr_one_send_intent
    ON run_provider_receipts(run_id, request_ordinal)
    WHERE lifecycle_state = 'SEND_INTENT';
CREATE UNIQUE INDEX uq_rpr_one_logical_ponr
    ON run_provider_receipts(run_id, request_ordinal)
    WHERE lifecycle_state = 'LOGICAL_PONR_CONSUMED';
CREATE UNIQUE INDEX uq_rpr_one_provider_io_entered
    ON run_provider_receipts(run_id, request_ordinal)
    WHERE lifecycle_state = 'PROVIDER_IO_ENTERED';
CREATE UNIQUE INDEX uq_rpr_one_terminal
    ON run_provider_receipts(run_id, request_ordinal)
    WHERE lifecycle_state IN ('DONE','FAILED','UNKNOWN','ABORTED');


CREATE TABLE host_store_operation_receipts (
    receipt_ordinal INTEGER NOT NULL PRIMARY KEY CHECK (receipt_ordinal > 0),
    segment_id INTEGER NOT NULL CHECK (segment_id > 0),
    segment_receipt_ordinal INTEGER NOT NULL CHECK (
        segment_receipt_ordinal BETWEEN 1 AND 65536
    ),
    operation_id TEXT NOT NULL CHECK (length(CAST(operation_id AS BLOB)) BETWEEN 1 AND 96),
    operation_version INTEGER NOT NULL CHECK (operation_version > 0),
    operation_class TEXT NOT NULL CHECK (operation_class IN ('MUTATION','ADMIN','INTERNAL')),
    request_sha256 TEXT NOT NULL CHECK (length(request_sha256)=64 AND request_sha256 NOT GLOB '*[^0-9a-f]*'),
    canonical_request_bytes BLOB NOT NULL CHECK (typeof(canonical_request_bytes)='blob' AND length(canonical_request_bytes) BETWEEN 1 AND 32768),
    semantic_key_sha256 TEXT NOT NULL CHECK (length(semantic_key_sha256)=64 AND semantic_key_sha256 NOT GLOB '*[^0-9a-f]*'),
    pre_writer_epoch INTEGER NOT NULL CHECK (pre_writer_epoch >= 0),
    post_writer_epoch INTEGER NOT NULL CHECK (post_writer_epoch > 0),
    pre_business_root_sha256 TEXT NOT NULL CHECK (length(pre_business_root_sha256)=64 AND pre_business_root_sha256 NOT GLOB '*[^0-9a-f]*'),
    post_business_root_sha256 TEXT NOT NULL CHECK (length(post_business_root_sha256)=64 AND post_business_root_sha256 NOT GLOB '*[^0-9a-f]*'),
    result_code TEXT NOT NULL CHECK (result_code IN ('APPLIED','IDEMPOTENT','NO_ROW_CHANGED','RECOVERY_PENDING','FAILED_RECOVERABLE','REPAIR_RESUMED','TRANSFORM_APPLIED','TRANSFORM_NOOP','INITIALIZED','ROTATION_PREPARED','ROTATION_FINALIZED')),
    result_sha256 TEXT NOT NULL CHECK (length(result_sha256)=64 AND result_sha256 NOT GLOB '*[^0-9a-f]*'),
    canonical_result_bytes BLOB NOT NULL CHECK (
        typeof(canonical_result_bytes)='blob' AND
        (length(canonical_result_bytes) BETWEEN 1 AND 65536 OR
         (operation_id='RUN_CANCEL_REQUEST_V1' COLLATE BINARY AND operation_version=1 AND
          operation_class='MUTATION' COLLATE BINARY AND result_code='APPLIED' COLLATE BINARY AND
          length(canonical_result_bytes) BETWEEN 65537 AND 33688579 AND
          substr(canonical_result_bytes,1,3)=X'A50002'))
    ),
    canonical_receipt_byte_count INTEGER NOT NULL CHECK (
        typeof(canonical_receipt_byte_count)='integer' AND
        ((length(canonical_result_bytes)<=65536 AND canonical_receipt_byte_count BETWEEN 602 AND 131072) OR
         (length(canonical_result_bytes)>65536 AND
          canonical_receipt_byte_count BETWEEN length(canonical_result_bytes)+1 AND 33722544))
    ),
    canonical_archive_index_byte_count INTEGER NOT NULL CHECK (typeof(canonical_archive_index_byte_count)='integer' AND canonical_archive_index_byte_count BETWEEN 1 AND 1073741824),
    post_activation_manifest_sha256 TEXT NOT NULL CHECK (length(post_activation_manifest_sha256)=64 AND post_activation_manifest_sha256 NOT GLOB '*[^0-9a-f]*'),
    transform_id TEXT,
    transform_version INTEGER,
    transform_bitmap_before INTEGER,
    transform_bitmap_after INTEGER,
    cleanup_request_id TEXT,
    cleanup_status_token_id BLOB,
    cleanup_status_token_sha256 TEXT,
    cleanup_status_token_retention_expires_at_utc_us INTEGER,
    cleanup_session_id TEXT,
    cleanup_generation INTEGER,
    cleanup_authority_mode TEXT,
    cleanup_purpose TEXT,
    cleanup_session_incarnation INTEGER,
    cleanup_row_version_before INTEGER,
    cleanup_row_version_after INTEGER,
    cleanup_peer_class TEXT,
    cleanup_capability TEXT,
    cleanup_precondition_sha256 TEXT,
    cleanup_authority_sha256 TEXT,
    cleanup_original_caller_instance_id BLOB,
    cleanup_original_connection_generation INTEGER,
    cleanup_original_connection_state TEXT,
    cleanup_recovery_enqueue_generation INTEGER,
    cleanup_connection_death_reason TEXT,
    cleanup_connection_death_sha256 TEXT,
    cleanup_active_run_member_count INTEGER,
    cleanup_active_run_members_root_sha256 TEXT,
    cleanup_stage TEXT,
    cleanup_stage_version INTEGER,
    cleanup_stage_result_root_sha256 TEXT,
    cleanup_close_barrier_id BLOB,
    cleanup_snapshot_locator TEXT,
    cleanup_snapshot_sha256 TEXT,
    cleanup_archive_receipt_id TEXT,
    cleanup_archive_receipt_version INTEGER,
    cleanup_archive_revision_before TEXT,
    cleanup_archive_revision_after TEXT,
    cleanup_archive_prior_root_sha256 TEXT,
    cleanup_archive_new_root_sha256 TEXT,
    cleanup_archive_receipt_sha256 TEXT,
    cleanup_archive_full_file_sha256 TEXT,
    cleanup_archive_mutation_authority_kind TEXT,
    cleanup_archive_mutation_owner_build_sha256 TEXT,
    cleanup_archive_mutation_original_caller_instance_id BLOB,
    cleanup_archive_mutation_original_connection_generation INTEGER,
    cleanup_archive_mutation_recovery_lease_id BLOB,
    cleanup_archive_mutation_recovery_fence INTEGER,
    cleanup_advance_authority_kind TEXT,
    cleanup_advance_owner_build_sha256 TEXT,
    cleanup_advance_original_caller_instance_id BLOB,
    cleanup_advance_original_connection_generation INTEGER,
    cleanup_advance_recovery_lease_id BLOB,
    cleanup_advance_recovery_fence INTEGER,
    cleanup_cancelled_run_count INTEGER,
    cleanup_cancelled_run_manifest_root_sha256 TEXT,
    cleanup_pending_turn_deleted_count INTEGER,
    cleanup_pending_turn_root_sha256 TEXT,
    cleanup_reply_outbox_deleted_count INTEGER,
    cleanup_reply_outbox_root_sha256 TEXT,
    cleanup_external_state_identity_sha256 TEXT,
    cleanup_tracked_session_count INTEGER,
    cleanup_tracked_session_root_sha256 TEXT,
    cleanup_complete_intent_count INTEGER,
    cleanup_complete_intent_root_sha256 TEXT,
    cleanup_tracked_complete_pair_root_sha256 TEXT,
    cleanup_recovery_lease_id BLOB,
    cleanup_recovery_fence INTEGER,
    cleanup_recovery_owner_build_sha256 TEXT,
    cleanup_recovery_expires_at_utc_us INTEGER,
    cleanup_failure_code TEXT,
    cleanup_failure_digest_sha256 TEXT,
    cleanup_failed_stage TEXT,
    cleanup_failure_receipt_identity_sha256 TEXT,
    cleanup_failed_at_utc_us INTEGER,
    cleanup_human_repair_receipt_id TEXT,
    cleanup_human_repair_receipt_sha256 TEXT,
    cleanup_repair_peer_class TEXT,
    cleanup_repair_capability TEXT,
    run_cancel_run_id TEXT,
    run_cancel_request_id TEXT,
    run_cancel_first_request_id TEXT,
    run_cancel_row_version_after INTEGER,
    prior_boot_id BLOB NOT NULL CHECK (length(prior_boot_id)=16),
    post_boot_id BLOB NOT NULL CHECK (length(post_boot_id)=16),
    committed_at_utc_us INTEGER NOT NULL CHECK (committed_at_utc_us BETWEEN 1 AND 253402300799999999),
    prior_receipt_sha256 TEXT NOT NULL CHECK (length(prior_receipt_sha256)=64 AND prior_receipt_sha256 NOT GLOB '*[^0-9a-f]*'),
    receipt_sha256 TEXT NOT NULL CHECK (length(receipt_sha256)=64 AND receipt_sha256 NOT GLOB '*[^0-9a-f]*'),
    UNIQUE (operation_id, operation_version, semantic_key_sha256, request_sha256),
    UNIQUE (cleanup_authority_sha256, cleanup_stage, cleanup_stage_version),
    UNIQUE (cleanup_session_id, cleanup_session_incarnation, cleanup_generation, cleanup_stage, cleanup_stage_version),
    UNIQUE (cleanup_session_id, cleanup_session_incarnation, cleanup_generation, cleanup_archive_receipt_id, cleanup_archive_receipt_version, cleanup_archive_receipt_sha256),
    UNIQUE (run_cancel_run_id, run_cancel_request_id),
    UNIQUE (run_cancel_run_id, run_cancel_first_request_id, run_cancel_row_version_after),
    UNIQUE (post_writer_epoch),
    UNIQUE (segment_id, segment_receipt_ordinal),
    CHECK (receipt_ordinal = post_writer_epoch AND post_writer_epoch = pre_writer_epoch + 1),
    CHECK (typeof(receipt_ordinal)='integer' AND typeof(segment_id)='integer' AND typeof(segment_receipt_ordinal)='integer' AND
           typeof(operation_id)='text' AND typeof(operation_version)='integer' AND
           typeof(operation_class)='text' AND typeof(request_sha256)='text' AND typeof(canonical_request_bytes)='blob' AND typeof(semantic_key_sha256)='text' AND
           typeof(pre_writer_epoch)='integer' AND typeof(post_writer_epoch)='integer' AND
           typeof(pre_business_root_sha256)='text' AND typeof(post_business_root_sha256)='text' AND
           typeof(result_code)='text' AND typeof(result_sha256)='text' AND typeof(canonical_result_bytes)='blob' AND typeof(canonical_receipt_byte_count)='integer' AND typeof(canonical_archive_index_byte_count)='integer' AND typeof(post_activation_manifest_sha256)='text' AND
           typeof(prior_boot_id)='blob' AND typeof(post_boot_id)='blob' AND typeof(committed_at_utc_us)='integer' AND
           typeof(prior_receipt_sha256)='text' AND typeof(receipt_sha256)='text'),
    CHECK (((transform_id IS NULL AND typeof(transform_id)='null') AND
            (transform_version IS NULL AND typeof(transform_version)='null') AND
            (transform_bitmap_before IS NULL AND typeof(transform_bitmap_before)='null') AND
            (transform_bitmap_after IS NULL AND typeof(transform_bitmap_after)='null')) OR
           (typeof(transform_id)='text' AND length(CAST(transform_id AS BLOB)) BETWEEN 1 AND 96 AND
            typeof(transform_version)='integer' AND transform_version > 0 AND
            typeof(transform_bitmap_before)='integer' AND transform_bitmap_before >= 0 AND
            typeof(transform_bitmap_after)='integer' AND transform_bitmap_after >= 0)),
    CHECK (((operation_id='RUN_CANCEL_REQUEST_V1') AND
            typeof(run_cancel_run_id)='text' AND length(CAST(run_cancel_run_id AS BLOB)) BETWEEN 1 AND 256 AND
            typeof(run_cancel_request_id)='text' AND length(CAST(run_cancel_request_id AS BLOB)) BETWEEN 1 AND 128 AND
            ((result_code IN ('APPLIED','IDEMPOTENT') AND typeof(run_cancel_first_request_id)='text' AND length(CAST(run_cancel_first_request_id AS BLOB)) BETWEEN 1 AND 128) OR
             (result_code='NO_ROW_CHANGED' AND (run_cancel_first_request_id IS NULL OR (typeof(run_cancel_first_request_id)='text' AND length(CAST(run_cancel_first_request_id AS BLOB)) BETWEEN 1 AND 128)))) AND
            typeof(run_cancel_row_version_after)='integer' AND run_cancel_row_version_after>=0) OR
           (operation_id<>'RUN_CANCEL_REQUEST_V1' AND run_cancel_run_id IS NULL AND run_cancel_request_id IS NULL AND run_cancel_first_request_id IS NULL AND run_cancel_row_version_after IS NULL)),
    CHECK (((operation_id NOT IN ('SESSION_CLEAR_INTENT_BEGIN_V1','SESSION_CLEAR_INTENT_ADVANCE_V1','SESSION_CLEAR_INTENT_RECOVER_V1','SESSION_CLEAR_ORIGINAL_CONNECTION_DEAD_V1','SESSION_CLEAR_FAIL_RECOVERABLE_V1','SESSION_CLEAR_REPAIR_RESUME_V1','SESSION_CLEAR_EXTERNAL_STATE_RECOVERY_PENDING_V1','SESSION_CLEAR_EXTERNAL_STATE_AUTHORITY_V1')) AND
            cleanup_request_id IS NULL AND cleanup_session_id IS NULL AND cleanup_generation IS NULL AND cleanup_authority_mode IS NULL AND cleanup_purpose IS NULL AND cleanup_session_incarnation IS NULL AND cleanup_row_version_before IS NULL AND cleanup_row_version_after IS NULL AND cleanup_peer_class IS NULL AND cleanup_capability IS NULL AND cleanup_precondition_sha256 IS NULL AND cleanup_authority_sha256 IS NULL AND cleanup_original_caller_instance_id IS NULL AND cleanup_original_connection_generation IS NULL AND cleanup_active_run_member_count IS NULL AND cleanup_active_run_members_root_sha256 IS NULL AND cleanup_stage IS NULL AND cleanup_stage_version IS NULL AND cleanup_stage_result_root_sha256 IS NULL AND cleanup_close_barrier_id IS NULL AND cleanup_snapshot_locator IS NULL AND cleanup_snapshot_sha256 IS NULL AND cleanup_cancelled_run_count IS NULL AND cleanup_cancelled_run_manifest_root_sha256 IS NULL AND cleanup_pending_turn_deleted_count IS NULL AND cleanup_pending_turn_root_sha256 IS NULL AND cleanup_reply_outbox_deleted_count IS NULL AND cleanup_reply_outbox_root_sha256 IS NULL AND cleanup_external_state_identity_sha256 IS NULL AND cleanup_tracked_session_count IS NULL AND cleanup_tracked_session_root_sha256 IS NULL AND cleanup_complete_intent_count IS NULL AND cleanup_complete_intent_root_sha256 IS NULL AND cleanup_tracked_complete_pair_root_sha256 IS NULL AND cleanup_recovery_lease_id IS NULL AND cleanup_recovery_fence IS NULL AND cleanup_recovery_owner_build_sha256 IS NULL AND cleanup_recovery_expires_at_utc_us IS NULL) OR
           ((operation_id IN ('SESSION_CLEAR_INTENT_BEGIN_V1','SESSION_CLEAR_INTENT_ADVANCE_V1','SESSION_CLEAR_INTENT_RECOVER_V1','SESSION_CLEAR_ORIGINAL_CONNECTION_DEAD_V1','SESSION_CLEAR_FAIL_RECOVERABLE_V1','SESSION_CLEAR_REPAIR_RESUME_V1')) AND
            typeof(cleanup_request_id)='text' AND length(CAST(cleanup_request_id AS BLOB)) BETWEEN 1 AND 128 AND typeof(cleanup_session_id)='text' AND length(CAST(cleanup_session_id AS BLOB)) BETWEEN 1 AND 256 AND typeof(cleanup_generation)='integer' AND cleanup_generation>0 AND cleanup_authority_mode IN ('ONLINE_PRESENT','REPLACEMENT_PRESENT_OR_ABSENT','MAINTENANCE_PRESENT_OR_ABSENT') AND cleanup_purpose IN ('SESSION_CANCEL','HISTORY_CLEAR','INTERACTIVE_NEW_SESSION','WECHAT_UNINSTALL') AND typeof(cleanup_session_incarnation)='integer' AND cleanup_session_incarnation>0 AND typeof(cleanup_row_version_before)='integer' AND cleanup_row_version_before>=0 AND typeof(cleanup_row_version_after)='integer' AND cleanup_row_version_after=cleanup_row_version_before+1 AND cleanup_peer_class IN ('HOST_RUNTIME','CLI','WECHAT_SERVICE_MANAGER') AND cleanup_capability IN ('SESSION_CLOSE_AND_PURGE','SESSION_HISTORY_CLEAR','SESSION_REBIND_PURGE','SESSION_UNINSTALL_PURGE') AND typeof(cleanup_precondition_sha256)='text' AND length(cleanup_precondition_sha256)=64 AND cleanup_precondition_sha256 NOT GLOB '*[^0-9a-f]*' AND typeof(cleanup_authority_sha256)='text' AND length(cleanup_authority_sha256)=64 AND cleanup_authority_sha256 NOT GLOB '*[^0-9a-f]*' AND typeof(cleanup_original_caller_instance_id)='blob' AND length(cleanup_original_caller_instance_id)=16 AND typeof(cleanup_original_connection_generation)='integer' AND cleanup_original_connection_generation>0 AND cleanup_stage IN ('BEGIN','CONNECTION_DEAD','RECOVERY_LEASE','SESSION_CLOSE_PREPARE','SESSION_CLOSE_FINALIZE','RUN_CANCEL_DRAIN','ARCHIVE','SWEEP','REPLAY','COMPLETE','FAIL_RECOVERABLE','REPAIR_RESUME') AND typeof(cleanup_stage_version)='integer' AND ((cleanup_stage='RECOVERY_LEASE' AND cleanup_stage_version=cleanup_recovery_fence) OR (cleanup_stage IN ('FAIL_RECOVERABLE','REPAIR_RESUME') AND cleanup_stage_version=cleanup_row_version_after) OR (cleanup_stage NOT IN ('RECOVERY_LEASE','FAIL_RECOVERABLE','REPAIR_RESUME') AND cleanup_stage_version=1)) AND typeof(cleanup_stage_result_root_sha256)='text' AND length(cleanup_stage_result_root_sha256)=64 AND cleanup_stage_result_root_sha256 NOT GLOB '*[^0-9a-f]*' AND
            ((operation_id='SESSION_CLEAR_INTENT_BEGIN_V1' AND cleanup_stage='BEGIN') OR (operation_id='SESSION_CLEAR_ORIGINAL_CONNECTION_DEAD_V1' AND cleanup_stage='CONNECTION_DEAD') OR (operation_id='SESSION_CLEAR_INTENT_RECOVER_V1' AND cleanup_stage='RECOVERY_LEASE') OR (operation_id='SESSION_CLEAR_FAIL_RECOVERABLE_V1' AND cleanup_stage='FAIL_RECOVERABLE') OR (operation_id='SESSION_CLEAR_REPAIR_RESUME_V1' AND cleanup_stage='REPAIR_RESUME') OR (operation_id='SESSION_CLEAR_INTENT_ADVANCE_V1' AND cleanup_stage IN ('SESSION_CLOSE_PREPARE','SESSION_CLOSE_FINALIZE','RUN_CANCEL_DRAIN','ARCHIVE','SWEEP','REPLAY','COMPLETE'))) AND
            ((cleanup_stage='SESSION_CLOSE_PREPARE' AND typeof(cleanup_close_barrier_id)='blob' AND length(cleanup_close_barrier_id)=16 AND cleanup_snapshot_locator IS NULL AND cleanup_snapshot_sha256 IS NULL) OR
             (cleanup_stage='SESSION_CLOSE_FINALIZE' AND typeof(cleanup_close_barrier_id)='blob' AND length(cleanup_close_barrier_id)=16 AND typeof(cleanup_snapshot_locator)='text' AND length(CAST(cleanup_snapshot_locator AS BLOB)) BETWEEN 1 AND 1024 AND typeof(cleanup_snapshot_sha256)='text' AND length(cleanup_snapshot_sha256)=64 AND cleanup_snapshot_sha256 NOT GLOB '*[^0-9a-f]*') OR
             (cleanup_stage NOT IN ('SESSION_CLOSE_PREPARE','SESSION_CLOSE_FINALIZE') AND cleanup_close_barrier_id IS NULL AND cleanup_snapshot_locator IS NULL AND cleanup_snapshot_sha256 IS NULL)) AND
            (((cleanup_purpose='SESSION_CANCEL' AND cleanup_stage IN ('BEGIN','RECOVERY_LEASE','RUN_CANCEL_DRAIN')) AND typeof(cleanup_active_run_member_count)='integer' AND cleanup_active_run_member_count BETWEEN 0 AND 156 AND typeof(cleanup_active_run_members_root_sha256)='text' AND length(cleanup_active_run_members_root_sha256)=64 AND cleanup_active_run_members_root_sha256 NOT GLOB '*[^0-9a-f]*') OR ((cleanup_purpose<>'SESSION_CANCEL' OR cleanup_stage NOT IN ('BEGIN','RECOVERY_LEASE','RUN_CANCEL_DRAIN')) AND cleanup_active_run_member_count IS NULL AND cleanup_active_run_members_root_sha256 IS NULL)) AND
            ((cleanup_stage='RUN_CANCEL_DRAIN' AND typeof(cleanup_cancelled_run_count)='integer' AND cleanup_cancelled_run_count>=0 AND cleanup_cancelled_run_count<=cleanup_active_run_member_count AND typeof(cleanup_cancelled_run_manifest_root_sha256)='text' AND length(cleanup_cancelled_run_manifest_root_sha256)=64 AND cleanup_cancelled_run_manifest_root_sha256 NOT GLOB '*[^0-9a-f]*') OR (cleanup_stage<>'RUN_CANCEL_DRAIN' AND cleanup_cancelled_run_count IS NULL AND cleanup_cancelled_run_manifest_root_sha256 IS NULL)) AND
            ((cleanup_stage='SWEEP' AND typeof(cleanup_pending_turn_deleted_count)='integer' AND cleanup_pending_turn_deleted_count>=0 AND typeof(cleanup_pending_turn_root_sha256)='text' AND length(cleanup_pending_turn_root_sha256)=64 AND cleanup_pending_turn_root_sha256 NOT GLOB '*[^0-9a-f]*' AND typeof(cleanup_reply_outbox_deleted_count)='integer' AND cleanup_reply_outbox_deleted_count>=0 AND typeof(cleanup_reply_outbox_root_sha256)='text' AND length(cleanup_reply_outbox_root_sha256)=64 AND cleanup_reply_outbox_root_sha256 NOT GLOB '*[^0-9a-f]*') OR (cleanup_stage<>'SWEEP' AND cleanup_pending_turn_deleted_count IS NULL AND cleanup_pending_turn_root_sha256 IS NULL AND cleanup_reply_outbox_deleted_count IS NULL AND cleanup_reply_outbox_root_sha256 IS NULL)) AND
            cleanup_external_state_identity_sha256 IS NULL AND cleanup_tracked_session_count IS NULL AND cleanup_tracked_session_root_sha256 IS NULL AND cleanup_complete_intent_count IS NULL AND cleanup_complete_intent_root_sha256 IS NULL AND cleanup_tracked_complete_pair_root_sha256 IS NULL AND
            ((cleanup_stage='RECOVERY_LEASE' AND typeof(cleanup_recovery_lease_id)='blob' AND length(cleanup_recovery_lease_id)=16 AND typeof(cleanup_recovery_fence)='integer' AND cleanup_recovery_fence>0 AND typeof(cleanup_recovery_owner_build_sha256)='text' AND length(cleanup_recovery_owner_build_sha256)=64 AND cleanup_recovery_owner_build_sha256 NOT GLOB '*[^0-9a-f]*' AND typeof(cleanup_recovery_expires_at_utc_us)='integer' AND cleanup_recovery_expires_at_utc_us BETWEEN 1 AND 253402300799999999) OR (cleanup_stage<>'RECOVERY_LEASE' AND cleanup_recovery_lease_id IS NULL AND cleanup_recovery_fence IS NULL AND cleanup_recovery_owner_build_sha256 IS NULL AND cleanup_recovery_expires_at_utc_us IS NULL))) OR
           ((operation_id IN ('SESSION_CLEAR_EXTERNAL_STATE_RECOVERY_PENDING_V1','SESSION_CLEAR_EXTERNAL_STATE_AUTHORITY_V1')) AND
            typeof(cleanup_request_id)='text' AND length(CAST(cleanup_request_id AS BLOB)) BETWEEN 1 AND 128 AND cleanup_session_id IS NULL AND cleanup_generation IS NULL AND cleanup_authority_mode IS NULL AND cleanup_session_incarnation IS NULL AND cleanup_row_version_before IS NULL AND cleanup_row_version_after IS NULL AND cleanup_precondition_sha256 IS NULL AND
            ((cleanup_peer_class='CLI' AND cleanup_purpose='INTERACTIVE_NEW_SESSION' AND cleanup_capability='SESSION_REBIND_PURGE') OR (cleanup_peer_class='WECHAT_SERVICE_MANAGER' AND cleanup_purpose='WECHAT_UNINSTALL' AND cleanup_capability='SESSION_UNINSTALL_PURGE')) AND
            typeof(cleanup_authority_sha256)='text' AND length(cleanup_authority_sha256)=64 AND cleanup_authority_sha256 NOT GLOB '*[^0-9a-f]*' AND cleanup_original_caller_instance_id IS NULL AND cleanup_original_connection_generation IS NULL AND cleanup_active_run_member_count IS NULL AND cleanup_active_run_members_root_sha256 IS NULL AND cleanup_stage IN ('RECOVERY_PENDING','EXTERNAL_STATE_AUTHORITY_APPLIED') AND cleanup_stage_version=1 AND typeof(cleanup_stage_result_root_sha256)='text' AND length(cleanup_stage_result_root_sha256)=64 AND cleanup_stage_result_root_sha256 NOT GLOB '*[^0-9a-f]*' AND cleanup_close_barrier_id IS NULL AND cleanup_snapshot_locator IS NULL AND cleanup_snapshot_sha256 IS NULL AND cleanup_cancelled_run_count IS NULL AND cleanup_cancelled_run_manifest_root_sha256 IS NULL AND cleanup_pending_turn_deleted_count IS NULL AND cleanup_pending_turn_root_sha256 IS NULL AND cleanup_reply_outbox_deleted_count IS NULL AND cleanup_reply_outbox_root_sha256 IS NULL AND
            typeof(cleanup_external_state_identity_sha256)='text' AND length(cleanup_external_state_identity_sha256)=64 AND cleanup_external_state_identity_sha256 NOT GLOB '*[^0-9a-f]*' AND typeof(cleanup_tracked_session_count)='integer' AND cleanup_tracked_session_count BETWEEN 0 AND 4096 AND typeof(cleanup_tracked_session_root_sha256)='text' AND length(cleanup_tracked_session_root_sha256)=64 AND cleanup_tracked_session_root_sha256 NOT GLOB '*[^0-9a-f]*' AND typeof(cleanup_complete_intent_count)='integer' AND cleanup_complete_intent_count BETWEEN 0 AND cleanup_tracked_session_count AND typeof(cleanup_complete_intent_root_sha256)='text' AND length(cleanup_complete_intent_root_sha256)=64 AND cleanup_complete_intent_root_sha256 NOT GLOB '*[^0-9a-f]*' AND typeof(cleanup_tracked_complete_pair_root_sha256)='text' AND length(cleanup_tracked_complete_pair_root_sha256)=64 AND cleanup_tracked_complete_pair_root_sha256 NOT GLOB '*[^0-9a-f]*' AND
            ((operation_id='SESSION_CLEAR_EXTERNAL_STATE_RECOVERY_PENDING_V1' AND cleanup_stage='RECOVERY_PENDING' AND result_code='RECOVERY_PENDING' AND cleanup_complete_intent_count<cleanup_tracked_session_count) OR (operation_id='SESSION_CLEAR_EXTERNAL_STATE_AUTHORITY_V1' AND cleanup_stage='EXTERNAL_STATE_AUTHORITY_APPLIED' AND result_code IN ('APPLIED','IDEMPOTENT') AND cleanup_complete_intent_count=cleanup_tracked_session_count)) AND cleanup_recovery_lease_id IS NULL AND cleanup_recovery_fence IS NULL AND cleanup_recovery_owner_build_sha256 IS NULL AND cleanup_recovery_expires_at_utc_us IS NULL)),
    CHECK (((operation_id='SESSION_CLEAR_INTENT_BEGIN_V1' OR operation_id='SESSION_CLEAR_FAIL_RECOVERABLE_V1' OR operation_id='SESSION_CLEAR_REPAIR_RESUME_V1' OR (operation_id='SESSION_CLEAR_INTENT_ADVANCE_V1' AND cleanup_stage='COMPLETE')) AND typeof(cleanup_status_token_id)='blob' AND length(cleanup_status_token_id)=32 AND typeof(cleanup_status_token_sha256)='text' AND length(cleanup_status_token_sha256)=64 AND cleanup_status_token_sha256 NOT GLOB '*[^0-9a-f]*') OR
           ((operation_id NOT IN ('SESSION_CLEAR_INTENT_BEGIN_V1','SESSION_CLEAR_FAIL_RECOVERABLE_V1','SESSION_CLEAR_REPAIR_RESUME_V1') AND (operation_id<>'SESSION_CLEAR_INTENT_ADVANCE_V1' OR cleanup_stage<>'COMPLETE')) AND cleanup_status_token_id IS NULL AND cleanup_status_token_sha256 IS NULL)),
    CHECK ((operation_id='SESSION_CLEAR_INTENT_ADVANCE_V1' AND cleanup_stage='COMPLETE' AND typeof(cleanup_status_token_retention_expires_at_utc_us)='integer' AND cleanup_status_token_retention_expires_at_utc_us BETWEEN 1 AND 253404892799999999) OR
           ((operation_id<>'SESSION_CLEAR_INTENT_ADVANCE_V1' OR cleanup_stage<>'COMPLETE') AND cleanup_status_token_retention_expires_at_utc_us IS NULL)),
    CHECK ((operation_id='SESSION_CLEAR_FAIL_RECOVERABLE_V1' AND result_code='FAILED_RECOVERABLE' AND typeof(cleanup_failure_code)='text' AND length(CAST(cleanup_failure_code AS BLOB)) BETWEEN 1 AND 96 AND typeof(cleanup_failure_digest_sha256)='text' AND length(cleanup_failure_digest_sha256)=64 AND cleanup_failure_digest_sha256 NOT GLOB '*[^0-9a-f]*' AND cleanup_failed_stage IN ('CONNECTION_DEAD','RECOVERY_LEASE','SESSION_CLOSE_PREPARE','SESSION_CLOSE_FINALIZE','RUN_CANCEL_DRAIN','ARCHIVE','SWEEP','REPLAY','COMPLETE') AND typeof(cleanup_failure_receipt_identity_sha256)='text' AND length(cleanup_failure_receipt_identity_sha256)=64 AND cleanup_failure_receipt_identity_sha256 NOT GLOB '*[^0-9a-f]*' AND typeof(cleanup_failed_at_utc_us)='integer' AND cleanup_failed_at_utc_us BETWEEN 1 AND 253402300799999999 AND cleanup_human_repair_receipt_id IS NULL AND cleanup_human_repair_receipt_sha256 IS NULL AND cleanup_repair_peer_class IS NULL AND cleanup_repair_capability IS NULL) OR
           (operation_id='SESSION_CLEAR_REPAIR_RESUME_V1' AND result_code='REPAIR_RESUMED' AND typeof(cleanup_failure_code)='text' AND length(CAST(cleanup_failure_code AS BLOB)) BETWEEN 1 AND 96 AND typeof(cleanup_failure_digest_sha256)='text' AND length(cleanup_failure_digest_sha256)=64 AND cleanup_failure_digest_sha256 NOT GLOB '*[^0-9a-f]*' AND cleanup_failed_stage IN ('CONNECTION_DEAD','RECOVERY_LEASE','SESSION_CLOSE_PREPARE','SESSION_CLOSE_FINALIZE','RUN_CANCEL_DRAIN','ARCHIVE','SWEEP','REPLAY','COMPLETE') AND typeof(cleanup_failure_receipt_identity_sha256)='text' AND length(cleanup_failure_receipt_identity_sha256)=64 AND cleanup_failure_receipt_identity_sha256 NOT GLOB '*[^0-9a-f]*' AND typeof(cleanup_failed_at_utc_us)='integer' AND cleanup_failed_at_utc_us BETWEEN 1 AND 253402300799999999 AND typeof(cleanup_human_repair_receipt_id)='text' AND length(CAST(cleanup_human_repair_receipt_id AS BLOB)) BETWEEN 1 AND 128 AND typeof(cleanup_human_repair_receipt_sha256)='text' AND length(cleanup_human_repair_receipt_sha256)=64 AND cleanup_human_repair_receipt_sha256 NOT GLOB '*[^0-9a-f]*' AND cleanup_repair_peer_class='CLI' AND cleanup_repair_capability='SESSION_CLEAR_REPAIR_RESUME') OR
           (operation_id NOT IN ('SESSION_CLEAR_FAIL_RECOVERABLE_V1','SESSION_CLEAR_REPAIR_RESUME_V1') AND cleanup_failure_code IS NULL AND cleanup_failure_digest_sha256 IS NULL AND cleanup_failed_stage IS NULL AND cleanup_failure_receipt_identity_sha256 IS NULL AND cleanup_failed_at_utc_us IS NULL AND cleanup_human_repair_receipt_id IS NULL AND cleanup_human_repair_receipt_sha256 IS NULL AND cleanup_repair_peer_class IS NULL AND cleanup_repair_capability IS NULL)),
    CHECK (((operation_id NOT IN ('SESSION_CLEAR_INTENT_BEGIN_V1','SESSION_CLEAR_INTENT_ADVANCE_V1','SESSION_CLEAR_INTENT_RECOVER_V1','SESSION_CLEAR_ORIGINAL_CONNECTION_DEAD_V1','SESSION_CLEAR_FAIL_RECOVERABLE_V1','SESSION_CLEAR_REPAIR_RESUME_V1')) AND cleanup_original_connection_state IS NULL AND cleanup_recovery_enqueue_generation IS NULL AND cleanup_connection_death_reason IS NULL AND cleanup_connection_death_sha256 IS NULL) OR
           (operation_id='SESSION_CLEAR_INTENT_BEGIN_V1' AND cleanup_original_connection_state='LIVE' AND cleanup_recovery_enqueue_generation=0 AND cleanup_connection_death_reason IS NULL AND cleanup_connection_death_sha256 IS NULL) OR
           (operation_id='SESSION_CLEAR_ORIGINAL_CONNECTION_DEAD_V1' AND cleanup_original_connection_state='DISCONNECTED' AND cleanup_recovery_enqueue_generation=1 AND cleanup_connection_death_reason IN ('TRANSPORT_CLOSED','FATAL_CHANNEL','CHECKIN_REVOKED','BROKER_BOOT_REPLACED') AND typeof(cleanup_connection_death_sha256)='text' AND length(cleanup_connection_death_sha256)=64 AND cleanup_connection_death_sha256 NOT GLOB '*[^0-9a-f]*') OR
           (operation_id='SESSION_CLEAR_INTENT_RECOVER_V1' AND cleanup_original_connection_state='DISCONNECTED' AND cleanup_recovery_enqueue_generation=1 AND cleanup_connection_death_reason IN ('TRANSPORT_CLOSED','FATAL_CHANNEL','CHECKIN_REVOKED','BROKER_BOOT_REPLACED') AND typeof(cleanup_connection_death_sha256)='text' AND length(cleanup_connection_death_sha256)=64 AND cleanup_connection_death_sha256 NOT GLOB '*[^0-9a-f]*') OR
           (operation_id IN ('SESSION_CLEAR_INTENT_ADVANCE_V1','SESSION_CLEAR_FAIL_RECOVERABLE_V1','SESSION_CLEAR_REPAIR_RESUME_V1') AND ((cleanup_original_connection_state='LIVE' AND cleanup_recovery_enqueue_generation=0 AND cleanup_connection_death_reason IS NULL AND cleanup_connection_death_sha256 IS NULL) OR (cleanup_original_connection_state='DISCONNECTED' AND cleanup_recovery_enqueue_generation=1 AND cleanup_connection_death_reason IN ('TRANSPORT_CLOSED','FATAL_CHANNEL','CHECKIN_REVOKED','BROKER_BOOT_REPLACED') AND typeof(cleanup_connection_death_sha256)='text' AND length(cleanup_connection_death_sha256)=64 AND cleanup_connection_death_sha256 NOT GLOB '*[^0-9a-f]*')))),
    CHECK ((cleanup_stage='ARCHIVE' AND cleanup_purpose='HISTORY_CLEAR' AND typeof(cleanup_archive_receipt_id)='text' AND length(CAST(cleanup_archive_receipt_id AS BLOB)) BETWEEN 1 AND 128 AND cleanup_archive_receipt_version=1 AND (cleanup_archive_revision_before IS NULL OR (typeof(cleanup_archive_revision_before)='text' AND length(cleanup_archive_revision_before)=32 AND cleanup_archive_revision_before NOT GLOB '*[^0-9a-f]*')) AND typeof(cleanup_archive_revision_after)='text' AND length(cleanup_archive_revision_after)=32 AND cleanup_archive_revision_after NOT GLOB '*[^0-9a-f]*' AND (cleanup_archive_revision_before IS NULL OR cleanup_archive_revision_before<>cleanup_archive_revision_after) AND typeof(cleanup_archive_prior_root_sha256)='text' AND length(cleanup_archive_prior_root_sha256)=64 AND cleanup_archive_prior_root_sha256 NOT GLOB '*[^0-9a-f]*' AND typeof(cleanup_archive_new_root_sha256)='text' AND length(cleanup_archive_new_root_sha256)=64 AND cleanup_archive_new_root_sha256 NOT GLOB '*[^0-9a-f]*' AND cleanup_archive_prior_root_sha256<>cleanup_archive_new_root_sha256 AND typeof(cleanup_archive_receipt_sha256)='text' AND length(cleanup_archive_receipt_sha256)=64 AND cleanup_archive_receipt_sha256 NOT GLOB '*[^0-9a-f]*' AND typeof(cleanup_archive_full_file_sha256)='text' AND length(cleanup_archive_full_file_sha256)=64 AND cleanup_archive_full_file_sha256 NOT GLOB '*[^0-9a-f]*' AND cleanup_archive_mutation_authority_kind IN ('ORIGINAL_ONLINE_CALLER','HOST_CLEAR_RECOVERY_WORKER') AND typeof(cleanup_archive_mutation_owner_build_sha256)='text' AND length(cleanup_archive_mutation_owner_build_sha256)=64 AND cleanup_archive_mutation_owner_build_sha256 NOT GLOB '*[^0-9a-f]*' AND ((cleanup_archive_mutation_authority_kind='ORIGINAL_ONLINE_CALLER' AND typeof(cleanup_archive_mutation_original_caller_instance_id)='blob' AND length(cleanup_archive_mutation_original_caller_instance_id)=16 AND typeof(cleanup_archive_mutation_original_connection_generation)='integer' AND cleanup_archive_mutation_original_connection_generation>0 AND cleanup_archive_mutation_recovery_lease_id IS NULL AND cleanup_archive_mutation_recovery_fence IS NULL) OR (cleanup_archive_mutation_authority_kind='HOST_CLEAR_RECOVERY_WORKER' AND cleanup_archive_mutation_original_caller_instance_id IS NULL AND cleanup_archive_mutation_original_connection_generation IS NULL AND typeof(cleanup_archive_mutation_recovery_lease_id)='blob' AND length(cleanup_archive_mutation_recovery_lease_id)=16 AND typeof(cleanup_archive_mutation_recovery_fence)='integer' AND cleanup_archive_mutation_recovery_fence>0))) OR
           (cleanup_stage IS NULL OR cleanup_stage<>'ARCHIVE') AND cleanup_archive_receipt_id IS NULL AND cleanup_archive_receipt_version IS NULL AND cleanup_archive_revision_before IS NULL AND cleanup_archive_revision_after IS NULL AND cleanup_archive_prior_root_sha256 IS NULL AND cleanup_archive_new_root_sha256 IS NULL AND cleanup_archive_receipt_sha256 IS NULL AND cleanup_archive_full_file_sha256 IS NULL AND cleanup_archive_mutation_authority_kind IS NULL AND cleanup_archive_mutation_owner_build_sha256 IS NULL AND cleanup_archive_mutation_original_caller_instance_id IS NULL AND cleanup_archive_mutation_original_connection_generation IS NULL AND cleanup_archive_mutation_recovery_lease_id IS NULL AND cleanup_archive_mutation_recovery_fence IS NULL),
    CHECK ((cleanup_stage IN ('SESSION_CLOSE_FINALIZE','ARCHIVE') AND cleanup_advance_authority_kind IN ('ORIGINAL_ONLINE_CALLER','HOST_CLEAR_RECOVERY_WORKER') AND typeof(cleanup_advance_owner_build_sha256)='text' AND length(cleanup_advance_owner_build_sha256)=64 AND cleanup_advance_owner_build_sha256 NOT GLOB '*[^0-9a-f]*' AND ((cleanup_advance_authority_kind='ORIGINAL_ONLINE_CALLER' AND typeof(cleanup_advance_original_caller_instance_id)='blob' AND length(cleanup_advance_original_caller_instance_id)=16 AND typeof(cleanup_advance_original_connection_generation)='integer' AND cleanup_advance_original_connection_generation>0 AND cleanup_advance_recovery_lease_id IS NULL AND cleanup_advance_recovery_fence IS NULL) OR (cleanup_advance_authority_kind='HOST_CLEAR_RECOVERY_WORKER' AND cleanup_advance_original_caller_instance_id IS NULL AND cleanup_advance_original_connection_generation IS NULL AND typeof(cleanup_advance_recovery_lease_id)='blob' AND length(cleanup_advance_recovery_lease_id)=16 AND typeof(cleanup_advance_recovery_fence)='integer' AND cleanup_advance_recovery_fence>0))) OR
           (cleanup_stage IS NULL OR cleanup_stage NOT IN ('SESSION_CLOSE_FINALIZE','ARCHIVE')) AND cleanup_advance_authority_kind IS NULL AND cleanup_advance_owner_build_sha256 IS NULL AND cleanup_advance_original_caller_instance_id IS NULL AND cleanup_advance_original_connection_generation IS NULL AND cleanup_advance_recovery_lease_id IS NULL AND cleanup_advance_recovery_fence IS NULL),
    CHECK ((operation_class='MUTATION' AND transform_id IS NULL AND result_code IN ('APPLIED','IDEMPOTENT','NO_ROW_CHANGED','RECOVERY_PENDING','FAILED_RECOVERABLE','REPAIR_RESUMED')) OR
           (operation_class='ADMIN' AND
            ((transform_id IS NULL AND result_code='INITIALIZED') OR
             (transform_id IS NOT NULL AND result_code IN ('TRANSFORM_APPLIED','TRANSFORM_NOOP')))) OR
           (operation_class='INTERNAL' AND transform_id IS NULL AND result_code IN ('ROTATION_PREPARED','ROTATION_FINALIZED')))
);
CREATE INDEX idx_host_store_operation_receipts_semantic
    ON host_store_operation_receipts(operation_id, semantic_key_sha256, post_writer_epoch);
CREATE INDEX idx_host_store_operation_receipts_cleanup
    ON host_store_operation_receipts(cleanup_session_id, cleanup_session_incarnation, cleanup_generation, cleanup_stage, cleanup_stage_version);
CREATE UNIQUE INDEX uq_host_store_operation_receipts_status_token_begin
    ON host_store_operation_receipts(cleanup_status_token_id)
    WHERE operation_id='SESSION_CLEAR_INTENT_BEGIN_V1';
CREATE UNIQUE INDEX uq_host_store_operation_receipts_status_token_status
    ON host_store_operation_receipts(cleanup_status_token_id,cleanup_stage,cleanup_stage_version)
    WHERE cleanup_status_token_id IS NOT NULL;
CREATE UNIQUE INDEX uq_host_store_operation_receipts_clear_failure
    ON host_store_operation_receipts(cleanup_session_id,cleanup_session_incarnation,cleanup_generation,cleanup_failure_receipt_identity_sha256)
    WHERE operation_id='SESSION_CLEAR_FAIL_RECOVERABLE_V1';
CREATE UNIQUE INDEX uq_host_store_operation_receipts_clear_repair
    ON host_store_operation_receipts(cleanup_session_id,cleanup_session_incarnation,cleanup_generation,cleanup_failure_receipt_identity_sha256,cleanup_human_repair_receipt_id,cleanup_human_repair_receipt_sha256)
    WHERE operation_id='SESSION_CLEAR_REPAIR_RESUME_V1';
CREATE INDEX idx_host_store_operation_receipts_external_state
    ON host_store_operation_receipts(cleanup_external_state_identity_sha256, cleanup_peer_class, cleanup_purpose, cleanup_capability, cleanup_stage_version);
CREATE INDEX idx_host_store_operation_receipts_run_cancel
    ON host_store_operation_receipts(run_cancel_run_id,run_cancel_request_id,run_cancel_first_request_id,run_cancel_row_version_after);

CREATE TABLE host_store_receipt_segments (
    segment_id INTEGER NOT NULL PRIMARY KEY CHECK (segment_id > 0),
    first_receipt_ordinal INTEGER NOT NULL CHECK (first_receipt_ordinal > 0),
    last_receipt_ordinal INTEGER NOT NULL CHECK (last_receipt_ordinal >= first_receipt_ordinal),
    receipt_count INTEGER NOT NULL CHECK (receipt_count BETWEEN 1 AND 65536),
    canonical_receipt_byte_count INTEGER NOT NULL CHECK (canonical_receipt_byte_count BETWEEN 1 AND 1073741824),
    canonical_archive_index_byte_count INTEGER NOT NULL CHECK (canonical_archive_index_byte_count BETWEEN 1 AND 1073741824),
    canonical_archive_envelope_byte_count INTEGER NOT NULL CHECK (canonical_archive_envelope_byte_count BETWEEN 182 AND 198),
    receipt_array_root_sha256 TEXT NOT NULL CHECK (length(receipt_array_root_sha256)=64 AND receipt_array_root_sha256 NOT GLOB '*[^0-9a-f]*'),
    prior_segment_sha256 TEXT NOT NULL CHECK (length(prior_segment_sha256)=64 AND prior_segment_sha256 NOT GLOB '*[^0-9a-f]*'),
    archived_head_receipt_sha256 TEXT NOT NULL CHECK (length(archived_head_receipt_sha256)=64 AND archived_head_receipt_sha256 NOT GLOB '*[^0-9a-f]*'),
    archive_content_sha256 TEXT NOT NULL CHECK (length(archive_content_sha256)=64 AND archive_content_sha256 NOT GLOB '*[^0-9a-f]*'),
    archive_byte_count INTEGER NOT NULL CHECK (archive_byte_count BETWEEN 1 AND 1073741824),
    archive_state TEXT NOT NULL CHECK (archive_state='SEALED'),
    sealed_at_utc_us INTEGER NOT NULL CHECK (sealed_at_utc_us BETWEEN 1 AND 253402300799999999),
    segment_sha256 TEXT NOT NULL UNIQUE CHECK (length(segment_sha256)=64 AND segment_sha256 NOT GLOB '*[^0-9a-f]*'),
    UNIQUE (first_receipt_ordinal),
    UNIQUE (last_receipt_ordinal),
    CHECK (receipt_count = last_receipt_ordinal - first_receipt_ordinal + 1),
    CHECK (archive_byte_count = canonical_receipt_byte_count + canonical_archive_index_byte_count + canonical_archive_envelope_byte_count),
    CHECK (canonical_archive_index_byte_count BETWEEN receipt_count AND 1073741824),
    CHECK (typeof(segment_id)='integer' AND typeof(first_receipt_ordinal)='integer' AND
           typeof(last_receipt_ordinal)='integer' AND typeof(receipt_count)='integer' AND typeof(canonical_receipt_byte_count)='integer' AND typeof(canonical_archive_index_byte_count)='integer' AND typeof(canonical_archive_envelope_byte_count)='integer' AND
           typeof(receipt_array_root_sha256)='text' AND typeof(prior_segment_sha256)='text' AND
           typeof(archived_head_receipt_sha256)='text' AND typeof(archive_content_sha256)='text' AND
           typeof(archive_byte_count)='integer' AND typeof(archive_state)='text' AND
           typeof(sealed_at_utc_us)='integer' AND typeof(segment_sha256)='text')
);

CREATE TABLE host_store_writer_state (
    singleton_id INTEGER NOT NULL PRIMARY KEY CHECK (singleton_id = 1),
    writer_epoch INTEGER NOT NULL CHECK (writer_epoch >= 0),
    boot_id BLOB NOT NULL CHECK (length(boot_id) = 16),
    last_committed_utc_us INTEGER NOT NULL CHECK (
        last_committed_utc_us BETWEEN 0 AND 253402300799999999
    ),
    last_clock_monotonic_us INTEGER NOT NULL CHECK (last_clock_monotonic_us >= 0),
    last_transaction_sha256 TEXT NOT NULL CHECK (
        length(last_transaction_sha256) = 64 AND
        last_transaction_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    activation_manifest_sha256 TEXT NOT NULL CHECK (
        length(activation_manifest_sha256)=64 AND activation_manifest_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    transform_bitmap INTEGER NOT NULL CHECK (transform_bitmap >= 0),
    defining_receipt_segment_id INTEGER,
    defining_receipt_ordinal INTEGER,
    defining_receipt_sha256 TEXT,
    active_segment_id INTEGER NOT NULL CHECK (active_segment_id > 0),
    active_segment_first_receipt_ordinal INTEGER NOT NULL CHECK (active_segment_first_receipt_ordinal > 0),
    active_segment_receipt_count INTEGER NOT NULL CHECK (active_segment_receipt_count BETWEEN 0 AND 65536),
    active_segment_canonical_byte_count INTEGER NOT NULL CHECK (active_segment_canonical_byte_count BETWEEN 0 AND 1073741824),
    active_segment_archive_index_byte_count INTEGER NOT NULL CHECK (active_segment_archive_index_byte_count BETWEEN 0 AND 1073741824),
    receipt_chain_head_sha256 TEXT NOT NULL CHECK (length(receipt_chain_head_sha256)=64 AND receipt_chain_head_sha256 NOT GLOB '*[^0-9a-f]*'),
    receipt_archive_root_sha256 TEXT NOT NULL CHECK (length(receipt_archive_root_sha256)=64 AND receipt_archive_root_sha256 NOT GLOB '*[^0-9a-f]*'),
    receipt_rotation_state TEXT NOT NULL CHECK (receipt_rotation_state IN ('OPEN','ROTATING')),
    CHECK (typeof(singleton_id)='integer' AND typeof(writer_epoch)='integer' AND typeof(boot_id)='blob' AND
           typeof(last_committed_utc_us)='integer' AND typeof(last_clock_monotonic_us)='integer' AND
           typeof(last_transaction_sha256)='text' AND typeof(activation_manifest_sha256)='text' AND
           typeof(transform_bitmap)='integer' AND typeof(active_segment_id)='integer' AND
           typeof(active_segment_first_receipt_ordinal)='integer' AND typeof(active_segment_receipt_count)='integer' AND typeof(active_segment_canonical_byte_count)='integer' AND typeof(active_segment_archive_index_byte_count)='integer' AND
           typeof(receipt_chain_head_sha256)='text' AND typeof(receipt_archive_root_sha256)='text' AND
           typeof(receipt_rotation_state)='text'),
    CHECK ((defining_receipt_segment_id IS NULL AND typeof(defining_receipt_segment_id)='null' AND
            defining_receipt_ordinal IS NULL AND typeof(defining_receipt_ordinal)='null' AND
            defining_receipt_sha256 IS NULL AND typeof(defining_receipt_sha256)='null') OR
           (typeof(defining_receipt_segment_id)='integer' AND defining_receipt_segment_id > 0 AND
            typeof(defining_receipt_ordinal)='integer' AND defining_receipt_ordinal > 0 AND
            typeof(defining_receipt_sha256)='text' AND length(defining_receipt_sha256)=64 AND
            defining_receipt_sha256 NOT GLOB '*[^0-9a-f]*')),
    CHECK ((active_segment_receipt_count=0 AND active_segment_archive_index_byte_count=0) OR
           (active_segment_receipt_count BETWEEN 1 AND 65536 AND active_segment_archive_index_byte_count BETWEEN active_segment_receipt_count AND 1073741824)),
    CHECK ((writer_epoch = 0 AND boot_id = zeroblob(16) AND
            last_committed_utc_us = 0 AND last_clock_monotonic_us = 0 AND
            activation_manifest_sha256 = printf('%064d',0) AND transform_bitmap = 0 AND
            defining_receipt_ordinal IS NULL AND active_segment_id=1 AND
            active_segment_first_receipt_ordinal=1 AND active_segment_receipt_count=0 AND active_segment_canonical_byte_count=0 AND active_segment_archive_index_byte_count=0 AND
            receipt_chain_head_sha256=printf('%064d',0) AND receipt_archive_root_sha256=printf('%064d',0) AND
            receipt_rotation_state='OPEN') OR
           (writer_epoch > 0 AND boot_id <> zeroblob(16) AND
            last_committed_utc_us > 0 AND defining_receipt_ordinal IS NOT NULL AND
            activation_manifest_sha256 <> printf('%064d',0) AND active_segment_receipt_count > 0 AND active_segment_canonical_byte_count > 0 AND active_segment_archive_index_byte_count > 0))
);
INSERT INTO host_store_writer_state(
    singleton_id, writer_epoch, boot_id, last_committed_utc_us,
    last_clock_monotonic_us, last_transaction_sha256, activation_manifest_sha256,
    transform_bitmap, defining_receipt_segment_id, defining_receipt_ordinal,
    defining_receipt_sha256, active_segment_id, active_segment_first_receipt_ordinal,
    active_segment_receipt_count, active_segment_canonical_byte_count, active_segment_archive_index_byte_count, receipt_chain_head_sha256,
    receipt_archive_root_sha256, receipt_rotation_state
) VALUES (
    1, 0, zeroblob(16), 0, 0,
    '0000000000000000000000000000000000000000000000000000000000000000',
    '0000000000000000000000000000000000000000000000000000000000000000',
    0, NULL, NULL, NULL, 1, 1, 0, 0, 0,
    '0000000000000000000000000000000000000000000000000000000000000000',
    '0000000000000000000000000000000000000000000000000000000000000000', 'OPEN'
);
CREATE TRIGGER runs_visibility_no_direct_publish
BEFORE INSERT ON main.runs
WHEN NEW.run_visibility='OUTCOME_VISIBLE'
BEGIN
    SELECT RAISE(ABORT,'HOST_STORE_RUN_VISIBILITY_TRANSITION_INVALID');
END;
CREATE TRIGGER runs_visibility_promote_only
BEFORE UPDATE OF run_visibility ON main.runs
WHEN NEW.run_visibility IS NOT OLD.run_visibility AND NOT (
    OLD.run_visibility='PREPARATION' AND OLD.state='created' AND OLD.row_version=0 AND
    NEW.run_visibility='OUTCOME_VISIBLE' AND NEW.state='running' AND NEW.row_version=1 AND
    NEW.run_id IS OLD.run_id AND
    EXISTS (SELECT 1 FROM main.run_outcome_escrows AS e WHERE e.run_id=OLD.run_id AND e.state='COLLECTING')
)
BEGIN
    SELECT RAISE(ABORT,'HOST_STORE_RUN_VISIBILITY_TRANSITION_INVALID');
END;
PRAGMA user_version = 3;
"""


class HostStoreSchemaError(RuntimeError):
    """HostStore 磁盘结构或种子与冻结定义不符。"""


class LegacyHostStoreCatalog(StrEnum):
    """允许进入下一步语义预检的两个旧库结构。"""

    CURRENT_FIVE = "L0-CURRENT-FIVE"
    PRE_RUN_CANCEL = "L0-PRE-RUN-CANCEL"


_LEGACY_CATALOG_VARIANTS = {
    "05a61872ef3d388d6a769807460587d504ada1b5062cab5e8326b56b5da4b652":
        LegacyHostStoreCatalog.CURRENT_FIVE,
    "18fc572a20b201f0673eb4769103a8755368b3db507a29a574fa9bd33ae5909f":
        LegacyHostStoreCatalog.PRE_RUN_CANCEL,
}


def _tuple_cursor(connection: sqlite3.Connection) -> sqlite3.Cursor:
    """获取采用 SQLite 原生元组读回的游标。

    Args:
        connection: 所有者提供的连接。

    Returns:
        不继承连接行工厂的游标。

    Raises:
        sqlite3.Error: 连接无法创建游标。
    """
    cursor = connection.cursor()
    cursor.row_factory = None
    return cursor


def _catalog_sha256(cursor: sqlite3.Cursor) -> str | None:
    """计算主库逻辑目录指纹，不纳入物理页位置。

    Args:
        cursor: 使用元组行工厂的 SQLite 游标。

    Returns:
        按类型和名称排序的 SQLite 目录四元组的紧凑 ASCII JSON 哈希。
        空目录返回 None。

    Raises:
        sqlite3.Error: SQLite 无法读取目录。
    """
    rows = cursor.execute(_CATALOG_SQL).fetchall()
    if not rows:
        return None
    return hashlib.sha256(json.dumps(rows, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def identify_legacy_host_store_catalog(connection: sqlite3.Connection) -> LegacyHostStoreCatalog:
    """校验持有旧库句柄的调用者读取到的结构。

    Args:
        connection: 所有者在同一快照内打开的非零字节旧库连接。

    Returns:
        精确匹配的旧库结构枚举。数据行仍须执行语义预检。

    Raises:
        HostStoreSchemaError: 版本、目录或对象定义不受支持。
        sqlite3.Error: SQLite 无法读取库。
    """
    variant, _ = _identify_legacy_catalog(_tuple_cursor(connection))
    return variant


def _identify_legacy_catalog(cursor: sqlite3.Cursor) -> tuple[LegacyHostStoreCatalog, bytes]:
    """在同一快照中匹配旧库目录并取得内容帧使用的目录身份。

    Args:
        cursor: 采用 SQLite 原生元组的游标。

    Returns:
        唯一允许的结构枚举和 32 字节目录摘要。

    Raises:
        HostStoreSchemaError: 旧库版本或目录不受支持。
        sqlite3.Error: SQLite 无法读取库。
    """
    if cursor.execute("PRAGMA main.user_version").fetchone() != (_LEGACY_USER_VERSION,):
        raise HostStoreSchemaError(_MIGRATION_CONFLICT)
    digest = _catalog_sha256(cursor)
    if digest is None:
        raise HostStoreSchemaError(_PREDECESSOR_EMPTY_HEADER)
    variant = _LEGACY_CATALOG_VARIANTS.get(digest)
    if variant is None:
        raise HostStoreSchemaError(_MIGRATION_CONFLICT)
    return variant, bytes.fromhex(digest)


def verify_host_store_v3_catalog(connection: sqlite3.Connection) -> None:
    """按冻结目录校验主库的 V3 结构和 user_version。

    Args:
        connection: 所有者在一致快照内打开的 SQLite 连接。

    Returns:
        无。

    Raises:
        HostStoreSchemaError: 版本不符、目录缺失或任一对象定义漂移。
        sqlite3.Error: SQLite 无法读取库。
    """
    cursor = _tuple_cursor(connection)
    if (
        cursor.execute("PRAGMA main.user_version").fetchone() != (HOST_STORE_USER_VERSION,)
        or _catalog_sha256(cursor) != _V3_CATALOG_SHA256
    ):
        raise HostStoreSchemaError(_MIGRATION_CONFLICT)


def verify_host_store_v3_seed(connection: sqlite3.Connection) -> None:
    """核对尚未激活的 V3 库的目录、种子及五张新表的初始状态。

    Args:
        connection: 所有者在一致快照内打开的 SQLite 连接。

    Returns:
        无。

    Raises:
        HostStoreSchemaError: V3 目录、版本、singleton 或初始数据漂移。
        sqlite3.Error: SQLite 无法读取库。
    """
    verify_host_store_v3_catalog(connection)
    cursor = _tuple_cursor(connection)
    writer_rows = cursor.execute("SELECT * FROM main.host_store_writer_state LIMIT 2").fetchall()
    if writer_rows != [_SEED_WRITER_ROW] or cursor.execute(
        """
        SELECT 1 FROM main.run_outcome_escrows
        UNION ALL SELECT 1 FROM main.run_provider_receipts
        UNION ALL SELECT 1 FROM main.host_store_operation_receipts
        UNION ALL SELECT 1 FROM main.host_store_receipt_segments
        UNION ALL SELECT 1 FROM main.runs WHERE run_visibility <> 'ORDINARY'
        LIMIT 1
        """
    ).fetchone() is not None:
        raise HostStoreSchemaError(_SEED_DRIFT)


def initialize_host_store_v3_staging(connection: sqlite3.Connection) -> None:
    """在调用者持有事务的空白暂存库内建立 V3 结构并核验。

    Args:
        connection: 已启用外键并在空白暂存库内开启写事务的专用连接。

    Returns:
        无。调用者负责提交或在任意失败时回滚。

    Raises:
        HostStoreSchemaError: 缺少事务或外键约束，暂存库非空白，或读回不符。
        sqlite3.Error: SQLite 无法建表或执行完整性检查。
    """
    cursor = _tuple_cursor(connection)
    if not connection.in_transaction or cursor.execute("PRAGMA foreign_keys").fetchone() != (1,):
        raise HostStoreSchemaError(_STAGING_TRANSACTION_REQUIRED)
    if (
        cursor.execute("PRAGMA main.user_version").fetchone() != (_LEGACY_USER_VERSION,)
        or _catalog_sha256(cursor) is not None
    ):
        raise HostStoreSchemaError(_MIGRATION_CONFLICT)

    _execute_schema_ddl(cursor, _HOST_STORE_V3_LEGACY_TABLES_DDL)
    _execute_schema_ddl(cursor, _HOST_STORE_V3_FINAL_DDL)
    _verify_host_store_v3_seed_integrity(connection)


def _execute_schema_ddl(cursor: sqlite3.Cursor, ddl: str) -> None:
    """逐条执行冻结 SQL，保留调用者事务。

    Args:
        cursor: 迁移所有者提供的游标。
        ddl: 静态且完整的 SQL 语句块。

    Returns:
        无。

    Raises:
        HostStoreSchemaError: SQL 块以不完整的语句结束。
        sqlite3.Error: 静态 SQL 执行失败。
    """
    # 使用 execute 保留调用者事务，避免 executescript 的隐式提交。
    statement: list[str] = []
    for line in ddl.splitlines(keepends=True):
        statement.append(line)
        if line.rstrip().endswith(";") and sqlite3.complete_statement("".join(statement)):
            cursor.execute("".join(statement))
            statement.clear()
    if "".join(statement).strip():
        raise HostStoreSchemaError(_MIGRATION_CONFLICT)


def _verify_host_store_v3_seed_integrity(connection: sqlite3.Connection) -> None:
    """核验新库种子、外键和 SQLite 物理完整性。

    Args:
        connection: 已包含 v3 结构的同一 SQLite 快照。

    Returns:
        无。

    Raises:
        HostStoreSchemaError: 种子、外键或完整性读回失败。
        sqlite3.Error: SQLite 校验无法执行。
    """
    verify_host_store_v3_seed(connection)
    cursor = _tuple_cursor(connection)
    if (
        cursor.execute("PRAGMA main.foreign_key_check").fetchone() is not None
        or cursor.execute("PRAGMA main.integrity_check").fetchall() != [("ok",)]
    ):
        raise HostStoreSchemaError(_MIGRATION_CONFLICT)
