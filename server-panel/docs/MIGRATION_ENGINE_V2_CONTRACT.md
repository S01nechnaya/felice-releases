# FELICE Migration Engine v2 — protocol and architecture

**Status: design specification, not an installed migration feature.** The current released panel supports a static-only migration ZIP pilot; full remote website/database transfer is not available yet.

## Purpose

One migration engine serves BOTH legacy hosting (Nginx/Apache/BrainyCP via a restricted SSH source adapter) and FELICE Panel-to-FELICE Panel moves (via a versioned, mutually authenticated export adapter). The destination panel orchestrates a server-to-server PULL. The administrator's browser only controls jobs and reads status; application data and database dumps never pass through the browser or a public GitHub repository.

## Stable adapters

- `legacy-ssh`: read-only inventory and scope-limited export helper on an explicitly trusted SSH host; pin the SSH host key, prohibit arbitrary shell command execution, use least-privilege delegated access.
- `felice-panel`: protocol-capability exchange (`felice-migration/v1`), source administrator approval for a selected site, a short-lived scoped export grant, mTLS or strictly host-key-pinned SSH.
- `destination`: single import path for both source adapters. Map sites to a previously registered `fsp-*` owner in either test or production; do not make a Linux user per site. Source UID/GID are never copied blindly.

## Site payload

Include inventory, web assets and private storage, CMS configuration, confirmed database link and consistent database snapshot, PHP extensions/settings, web-server rewrite rules, cron/workers and integrations, TLS/DNS plan, per-file hashes and snapshot identity. No credentials or raw configuration body appears in the job descriptor or logs. Store protected secrets only in the destination's secret store and never in GitHub.

## Workflow and safety

1. Connect source and verify the identity/permissions; inventory without changes.
2. Select a site, inspect real document root, PHP, databases, storage and dependencies.
3. Create a per-site plan, choose the pre-created destination owner and a private staging host; require explicit administrator consent.
4. Prepare verified backups and a consistent source snapshot. `--single-transaction` alone is not sufficient for non-transactional tables; handle those separately.
5. Stream/chunk files and DB directly between servers into private staging, verify checksums, support resumable transfers and log factual progress.
6. Render a new destination-specific Nginx/PHP-FPM configuration rather than copying the legacy Apache/Nginx config unchanged.
7. Launch isolated test copy with emails, payments, webhooks, cron and real order processing blocked; verify application and DB behaviors.
8. Independently authorize final synchronization, source write freeze/maintenance (if required), DNS/routing cutover and health acceptance.
9. Keep the source online for rollback. After cutover, never claim a trivial rollback: reconcile any orders/writes on the destination before reversing traffic.

Jobs persist across browser restarts; states include `draft`, `connected`, `discovered`, `planned`, `snapshot_ready`, `transferring`, `transferred`, `staged`, `verified`, `ready_for_cutover`, `cutover`, `monitoring`, `completed`, `paused`, `failed`, `cancelled` and `rolled_back`. Cutover cannot start implicitly.

## Contracts and acceptance

The accompanying `felice-migration-job-v1.schema.json` describes a **secret-free** job. Both source adapters must pass the same contract tests and the same destination import/checksum tests.

Acceptance gates: no arbitrary SSH/agent operations; pinned host keys; explicit source consent for panel-to-panel; strict source-site scope; manual owner assignment; no cross-environment assignment; consistent database snapshot; intact file hashes; safe restart/resume; no DNS/mail changes during preview; and end-to-end testing on an OpenCart fixture before enabling production cutover.

**Release approach:** implement and exercise the engine in a development branch, then publish one consolidated signed Test release only after source adapter + staging + end-to-end acceptance gates pass. No automatic live-site migration in the current 0.7.7 release.
