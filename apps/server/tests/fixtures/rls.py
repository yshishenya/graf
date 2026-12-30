from __future__ import annotations

RLS_DIRECT_WORKSPACE_TABLES = {
    "workspaces",
    "workspace_memberships",
    "registered_devices",
    "workspace_auth_policies",
    "auth_sessions",
    "workspace_provider_link_states",
    "auth_callback_states",
    "auth_audit_events",
    "auth_rate_limit_buckets",
    "workspace_consent_copy",
    "meetings",
    "media_revisions",
    "upload_sessions",
    "temporary_upload_objects",
    "track_artifacts",
    "manifest_snapshots",
    "ingest_audit_events",
    "processing_placeholders",
    "processing_workflows",
    "mediascribe_jobs",
    "processing_results",
    "transcript_segments",
    "diarization_segments",
    "meeting_speaker_names",
    "processing_audit_events",
    "processing_dependency_states",
    "meeting_share_grants",
    "meeting_artifact_policies",
    "meeting_egress_audit_events",
    "export_packages",
    "meeting_deletion_requests",
    "meeting_deletion_artifact_states",
    "meeting_deletion_reports",
    "retention_policy_snapshots",
    "local_purge_tasks",
    "meeting_lifecycle_audit_events",
    "dispatch_intents",
    "meeting_deletion_fences",
    "meeting_purge_journal",
    "meeting_outcome_sets",
    "meeting_outcome_items",
    "meeting_outcome_generation_attempts",
    "meeting_summary_slots",
    "server_notifications",
    "summary_templates",
    "generation_calls",
    "meeting_share_invitations",
    "meeting_share_rate_limit_buckets",
    "calendar_sources",
    "calendar_credential_envelopes",
    "external_calendars",
    "calendar_event_snapshots",
    "calendar_participants",
    "conference_link_candidates",
    "recording_calendar_match_attempts",
    "recording_calendar_context_links",
    "calendar_reminder_states",
    "calendar_settings_preferences",
    "calendar_audit_events",
    "support_incidents",
    "workspace_invitations",
    "workspace_join_offers",
    "workspace_quota_policies",
    "workspace_usage_daily",
    "user_usage_daily",
    "admin_audit_events",
    "meeting_target_registry_versions",
    "meeting_detection_telemetry_batches",
    "meeting_detection_target_health_rollups",
    "meeting_detection_candidates",
    "meeting_detection_review_actions",
    "meeting_detection_non_target_rules",
    "meeting_detection_telemetry_rate_limit_buckets",
    "playback_normalization_jobs",
    "playback_normalization_attempts",
    "playback_backfill_runs",
    "account_merge_intents",
    "account_merge_journals",
    "meeting_comments",
    "meeting_comment_mentions",
    "meeting_comment_reactions",
    "recording_origin_cancellations",
    "published_meeting_summaries",
    "summary_delivery_batches",
    "summary_recipient_deliveries",
    "summary_email_suppressions",
    "summary_sharing_preferences",
    "summary_auto_send_rules",
    "summary_auto_send_exceptions",
    "global_meeting_detection_candidates",
    "global_meeting_detection_candidate_reporters",
}

RLS_INHERITED_WORKSPACE_TABLES = {
    "upload_parts",
    "auth_session_device_bindings",
    "external_identities",
    "meeting_target_registry_entries",
}

RLS_ORGANIZATION_TABLES = {
    "organizations",
    "user_identities",
}

RLS_OPERATOR_TABLES = {
    "prompt_optimization_runs",
    "prompt_optimization_call_ledger",
}

RLS_BILLING_TABLES = {
    "billing_receipt_identities",
    "billing_receipt_observation_deltas",
    "billing_reconciliation_observations",
    "billing_registry_imports",
    "billing_registry_gaps",
    "billing_plan_versions",
    "promotion_campaigns",
    "promotion_redemptions",
    "workspace_subscriptions",
    "trial_activations",
    "billing_operations",
    "billing_invoices",
    "billing_payment_methods",
    "billing_entitlement_grants",
    "observed_provider_refunds",
    "free_usage_windows",
    "usage_reservations",
    "usage_ledger_entries",
    "storage_reservations",
    "storage_notification_states",
    "storage_notification_scan",
    "time_credit_ledger_entries",
    "billing_audit_events",
    "billing_notification_deliveries",
    "billing_notification_preferences",
    "fair_use_reviews",
    "billing_webhook_events",
    "billing_storage_price_versions",
    "billing_storage_entitlement_grants",
    "billing_purchase_quotes",
    "billing_acceptance_budgets",
    "billing_acceptance_reservations",
    "referral_links",
    "referral_attributions",
    "account_closure_requests",
}

# Migration 0123: the owner's rows in any workspace; checked in test_agent_access_rls.
RLS_AGENT_ACCESS_TABLES = {
    "agent_authorization_requests",
    "agent_connections",
    "agent_oauth_clients",
    "agent_secrets",
}

# Migrations 0106 and 0108: F273 consent and activation control tables under Forced RLS.
RLS_ANALYTICS_CONTROL_TABLES = {
    "product_activation_milestones",
    "public_analytics_choices",
}

# F273 local-access tables verified as non-RLS by restore_replay.check_local_access.
RLS_EXPLICIT_UNRESTRICTED_TABLES = {
    "anonymous_page_aggregate_buckets",
    "client_acquisition_attributes",
    "public_visit_attributions",
}

RLS_COVERED_TABLES = (
    RLS_DIRECT_WORKSPACE_TABLES
    | RLS_INHERITED_WORKSPACE_TABLES
    | RLS_ORGANIZATION_TABLES
    | RLS_OPERATOR_TABLES
    | RLS_BILLING_TABLES
    | RLS_AGENT_ACCESS_TABLES
    | RLS_ANALYTICS_CONTROL_TABLES
)

RLS_ALLOWED_MAINTENANCE_OPERATIONS = {
    "migration_verification",
    "production_smoke_setup",
    "production_smoke_cleanup",
    "backup_restore_rehearsal",
    "operator_diagnostics",
    "playback_normalization_inventory",
    "playback_normalization_dispatch",
    "prompt_optimization",
    "outcome_dispatch_reconciliation",
    "deletion_purge_reconciliation",
    "retention_scan",
    "outcome_initial_baseline_reconciliation",
    "billing_reconciliation",
    "account_merge",
    "processing_recovery_reconciliation",
}
