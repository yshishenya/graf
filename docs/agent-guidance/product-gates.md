# Product Gates

Use this file with `docs/agent-guidance/constitution.md`,
`docs/prd-voice-layer-final.md`, and `docs/current-product-status.md`.

## Capture And Platform

- The MVP recording path is macOS system-audio-first.
- The former separate audio-routing implementation is removed legacy. It must
  not be packaged, started, repaired, or represented as an available fallback.
- Any future advanced-routing work requires a new approved Spec Kit slice,
  safety evidence, packaging model, and rollback plan; it must not revive the
  removed implementation.
- Capture-critical macOS implementation is native by default:
  Swift/Cocoa/ScreenCaptureKit/AVFoundation/Core Audio where appropriate.
- Windows and other platforms require separate future native stacks and
  architecture decisions.
- Manual `Record` remains available when native capture prerequisites are met;
  `Stop` remains available throughout active capture, including after a failure.
- Active capture must always have a persistent local visible indicator and a
  one-action stop path.
- No user or admin setting may make active capture invisible.
- Target-scoped automatic recording is a protected MVP capability. The active
  contract is advanced by Feature `214-reliable-auto-recording` and uses the
  verified native macOS meeting-app registry and the `Автозапись` settings
  page. Each app has exactly one local state: `Всегда`, `Спрашивать` or
  `Никогда`; a new installation defaults every app to `Спрашивать`.
- In `Спрашивать`, the prompt shows the designed eight-second countdown and
  starts the current recording when it expires. `Записать` starts immediately
  and `Не записывать` suppresses the current recording. With `Запомнить выбор`,
  those actions persist `Всегда` and `Никогда` respectively; without it the
  setting does not change. `Всегда` bypasses the prompt and `Никогда` shows no
  prompt. All states remain visible, accessible and reversible in settings.
- The three-state preference is client-owned. Server assisted-auto-start policy
  and acknowledgement are not start gates and must be removed only after a
  compatible client that ignores them has shipped. Approved-target detection, permissions, local
  storage, visible indicator and one-action Stop remain mandatory.
- Constitution 7 removes workspace legal-policy setup, participant-notice and
  legal-consent verification from recording prerequisites for all users.
  Do not add a replacement dialog/server approval or fabricate consent records.
  User-agreement work is separate; auth, workspace data access, OS permissions,
  capture integrity and release checks are unchanged.
- A bulk `Для всех приложений` choice applies one of the same three values to
  currently known apps. It is not a fourth state or a global “record arbitrary
  audio” switch.
- Removing or materially weakening the target list, per-app permission,
  countdown, automatic start, remembrance choice or three-state settings
  requires a new approved Spec Kit feature with migration/compatibility notes,
  focused regression tests, and explicit product-owner approval.

## Audio, Artifacts, And Diagnostics

- Features that touch capture, recording integrity, buffering, permissions,
  system audio, microphone capture, or future advanced-routing UX must define
  measurable latency, dropout, track alignment, authorization, recovery,
  degraded-state, and QA requirements.
- Langfuse observations and the retained Generation Call ledger intentionally
  retain complete plaintext transcript/model content for internal-MVP debugging;
  Temporal History intentionally retains the complete plaintext transcript.
  Ordinary product logs, screenshots, audit, and committed evidence remain
  metadata-only.
- Never include raw audio, transcript text, credentials, tokens, signed URLs,
  passwords, live local paths, or private meeting content in committed evidence.

## Server, Storage, And AI Boundaries

- GRAF-owned meeting data stays in configured owner-controlled
  infrastructure by default.
- Content-bearing LLM calls leave GRAF only through an owner-controlled,
  explicitly allowlisted LiteLLM gateway. GRAF workers never store upstream
  provider credentials or call upstream model endpoints directly.
- Every LiteLLM route that can receive meeting content requires operator
  approval for destination, data classes, retention/deletion limits, and
  rollback. Langfuse Prompt Config is the single editable authority for prompt
  text, selected LiteLLM model route, allowlisted request-level generation
  settings, and strict response format. Meeting generation follows the
  single-call boundary in Constitution §III: pin one exact prompt/config,
  validate structure and source references, save and publish under existing
  access/source/deletion fences. Do not add extraction/judge calls, semantic
  rejection or root/qualification/promotion-event authorization to that path.
  Development selection never falls back to production. Production label
  movement is a separately approved release operation, not a runtime
  qualification service; Langfuse label mutation is not native compare-and-set.
  GRAF has no separate model allowlist, route-binding descriptor or special
  route-binding request/response headers. Reported provider/model provenance
  remains nullable and is not inferred from the requested alias. Historical
  observation records retain their original hashes and provenance.
  LiteLLM owns mapping to the approved upstream
  provider and upstream secrets; workflow code owns neither.
- A private Langfuse Cloud EU project with public trace publishing disabled is
  explicitly approved for internal-MVP AI observability and prompt control; each
  deployment must configure and allowlist its destination and operator-managed
  project roles.
- Desktop clients never send audio directly to MediaScribe and never store
  MediaScribe credentials.
- MediaScribe credentials are server-side only.
- Each completed outcome model call whose response reaches GRAF has exactly one
  logical Generation Call and intended Langfuse `generation` identity binding
  the compiled logical request, complete pinned canonical transcript, raw
  response and validated result. Related AI workflow observations may contain
  the same plaintext content when useful for debugging; GRAF does not redact,
  mask, truncate, encrypt, or delete it.
- Langfuse v4 duplicate ingest is not an upsert or exactly-once guarantee. The
  sole publisher records pending/confirmed/ambiguous delivery, retries only a
  proven pre-export failure, never repeats inference, and collapses any physical
  duplicate by Generation Call identity before evaluation or annotation.
- Raw audio and runtime credentials are not model inputs and are not deliberately
  attached as observability attributes. Credential-like speech inside the
  canonical transcript is preserved verbatim without masking.
- A call that may have left GRAF but has no durably captured response is marked
  `ambiguous`; missing response content is never fabricated.
- Langfuse uses the configured private EU destination and deterministic
  observation identity. One sole publisher keeps each completed-call delivery
  durably pending until confirmation, including after meeting deletion; export
  retry never repeats a completed model call, and recording/transcription remain
  available during an outage.
- Langfuse cannot own meeting, acceptance, or deletion truth. Prompt fetch may
  fall back only to an integrity-checked export of the same promoted Langfuse
  version; with no approved snapshot, AI generation waits.
- Outcome-generation Temporal History contains the complete canonical transcript
  in plaintext and may naturally contain other workflow/failure content. The
  exact full request/response/result is guaranteed in Langfuse and the retained
  Generation Call ledger rather than deliberately duplicated in History.
  Deterministic plaintext chunks stay within both pre/post-serialization payload,
  transaction, and History limits and reconstruct the transcript without omission.
- Do not add a transcript PayloadCodec, application-layer encryption, masking,
  redaction, or GRAF-managed Temporal History deletion for the internal MVP.
  Search Attributes and Memo remain bounded operational indexes, not transcript
  storage.
- Durable model calls and offline prompt optimization use Temporal. GEPA may
  create exact numeric candidate prompt versions and evaluation evidence with
  no manually assigned deployment label, but project-global
  production labels require exact-target evaluation, deployment-operator
  approval and numeric read-back. Automated production promotion is disabled.
- Feature 121 prompt optimization is synthetic-only. Any later use of real
  transcript/output/feedback requires an approved consent, provenance,
  retention, deletion-invalidation, and owner-controlled storage design.
- Synthetic optimizer Langfuse observations and Temporal histories may contain
  complete plaintext inputs, outputs, judge feedback, and optimizer state;
  real-meeting optimization remains out of scope for Feature 121.
- External dependency features must define egress, secret, timeout, failure,
  retention, and deletion behavior.

## Deletion Truth

- Product copy must not promise universal erasure outside `GRAF` control.
- Preferred deletion wording: "Delete this meeting everywhere GRAF
  controls."
- Deletion reports must distinguish server purge, local desktop purge, backup
  expiry, MediaScribe state, diagnostics, post-egress limits, and unreachable
  clients. They must state that the retained GRAF Generation Call ledger,
  Langfuse observations, and Temporal History are not deleted by meeting
  deletion.
- If a dependency cannot confirm deletion, the UI and admin report must say so.

## UX Reference Fidelity

- UI may faithfully reproduce the approved observable Krisp UX/UI/IA,
  including layout, hierarchy, navigation, interaction states and visible copy.
- Functional UI labels and interaction microcopy may match the approved
  observable reference literally; no paraphrase or brand-distance rewrite is
  required merely because the result matches Krisp.
- Review measures reference fidelity and documents deviations required by
  accessibility, localization, privacy, security, deletion truth or a known
  reference defect; first-glance brand distance is not required.
- Ordinary black-box visual/behavioral product inspection and read-only
  clean-room inspection of locally installed Krisp client/frontend packages
  (such as `app.asar` structure and observable client modules) are permitted as
  UX/UI/IA research to understand interface mechanics and client behavior,
  aligned with Constitution VII (7.2.0).
- GRAF implementation code must be independently written (clean-room).
  Copying or reusing competitor source code, extracted assets, binaries,
  trademarks, private APIs, protocols, secrets or private user content, as
  well as bypassing authentication, licensing, DRM, paywalls, permissions or
  patching third-party binaries, remain strictly prohibited. Third-party assets,
  logos and trademarks require documented usage rights. GRAF-specific legal,
  consent, privacy, plan/pricing and marketing claims remain independently
  truthful and applicable.
- High-risk UX includes tray/widget, onboarding, deletion, admin policy,
  accessibility, localization, and unavailable/degraded states.

## Billing, Account, And Redaction Boundaries

- Browser and desktop clients are untrusted for money, role, promo, referral,
  and entitlement decisions; amounts, eligibility, catalog prices, and
  entitlements are always computed and persisted server-side.
- YooKassa API, webhook, and referral secrets stay server-side only (mounted
  read-only only into `rec-api`, `rec-processing-worker`, and `rec-maintenance`,
  never into clients, logs, audit rows, or evidence). Saved payment methods
  store only Fernet-sealed opaque references and masked `•••• 1234` labels;
  key rotation uses the dedicated `TWOBRAIN_BILLING_PAYMENT_METHOD_ENCRYPTION_KEY_FILE`
  (leaving `credential_encryption_key_file` intact for calendars and sharing)
  and keeps all still-referenced previous versions readable via
  `TWOBRAIN_BILLING_PAYMENT_METHOD_PREVIOUS_KEYS`.
- GRAF exposes no product refund mutation or support-correspondence store;
  refunds remain an external email/backoffice process (`mailto:` with safe
  invoice reference only).
- Webhook ingress is fail-closed on dedicated `:8443` TLS with YooKassa CIDR
  allowlist, 256 KiB bounded body streaming, explicit `test|production`
  environment match, and proxy-overwritten `X-Billing-Webhook-Secret`; raw
  webhook bodies are never persisted or logged.
- Financial and account-billing pages fail closed for third-party browser
  analytics (PostHog autocapture/replay and Yandex/Webvisor disabled, shell
  masking attributes present). Secret-bearing URLs (`/r/{token}`,
  `/referral/{token}`, `/billing/handoff`, share links) must not leak tokens or
  query parameters into application or reverse-proxy logs and must emit
  `Cache-Control: private, no-store`, `Pragma: no-cache`,
  `Referrer-Policy: no-referrer`, and `X-Robots-Tag: noindex, nofollow, noarchive`.
- Structured logs, billing audit metadata, analytics guards, and evidence
  scanners must redact or reject PAN/CVC, provider secrets, raw webhooks,
  receipt contacts, promo codes, referral tokens, support email bodies, and
  private meeting content.
- Every billing and account-closure table must remain in the forced PostgreSQL
  RLS inventory (`RLS_BILLING_TABLES` / `RLS_COVERED_TABLES`) with verified
  same-tenant, cross-tenant, and non-bypass app/maintenance role checks.
- Every billing, referral, fair-use, and destructive account mutation requires
  CSRF protection and current workspace/owner authorization; destructive
  browser account actions additionally require a cookie-only browser session.

## Deployment

- MVP server target is `2brain.dev` with public URL
  `https://rec.2brain.pro`.
- MVP infrastructure runs in Docker containers.
- Dedicated Postgres and MinIO are required for `2brain_rec`.
- Temporal is the selected durable workflow engine unless the constitution is
  amended.
- Deployment features require Docker secret handling, health checks, backups,
  restore, rollback, log redaction, and disk-full behavior.
