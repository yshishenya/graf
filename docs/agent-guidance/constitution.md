<!--
Sync Impact Report — 2026-12-20, clean-room Krisp client inspection boundary
Version change: 7.1.0 -> 7.2.0
Authority: explicit product-owner instruction on 2026-12-20 to allow inspecting installed Krisp client source/bundles to understand how UI, state, and interactions are structured.
Modified principle: VII. Reference-Fidelity Product Design — explicitly permits read-only local inspection and reverse-engineering research of installed Krisp packaged frontend/app bundles, Electron `app.asar` structure, and observable client code strictly to study UX/UI/IA mechanics and client behavior; preserves clean-room independent implementation, non-copying of third-party code/assets/secrets/private user content, and anti-circumvention prohibitions (no bypassing auth, licensing, DRM, access controls, or direct calls to private competitor APIs).
Follow-up items: synchronize `docs/agent-guidance/product-gates.md` (`UX Reference Fidelity`) with Constitution 7.2.0 before/alongside the next reference-research task.
No application, release, deployment, or GitHub state was changed by this amendment.

Sync Impact Report — 2026-09-20, automatic independent checklist review
Version change: 7.0.0 -> 7.1.0
Added governance gate: before implementation of an active slice with a reviewer-owned checklist, an independent read-only reviewer agent is started automatically; it checks every item against evidence, marks only supported items, records reasons for unsupported items, rereads the checklist and reports totals. The reviewer may edit only the checklist and separate review report; failed or unverifiable review leaves the gate unsatisfied.
Dependent process surfaces updated: AGENTS.md, docs/agent-guidance/spec-kit-flow.md, and .agents/skills/speckit-implement/SKILL.md.
No application, release, deployment, or GitHub state was changed by this amendment.

Sync Impact Report — merged 2026-09-08
Version change: 6.0.0 -> 7.0.0

This file carries two parallel 7.0.0 amendments that were authored on separate
branches from the same 6.0.0 base. Merging them yields one 7.0.0 amendment.

Amendment A — 2026-09-06, Feature 200 Windows desktop.
Authority: explicit product-owner decision on 2026-09-06 to remove legal/notice
recording prerequisites and keep Windows behavior aligned with current macOS.
Validation lane: high-risk governance, constitution-only stage.
Modified principles:
- II. Visible Consent And User Control -> Visible Capture And User Control:
  remove workspace notice/legal-policy setup, participant-notice declarations
  and legal-consent verification as recording prerequisites for all users.
- VII. Reference-Fidelity Product Design: refer to user control rather than
  reintroducing the removed recording-consent gate through reference review.
Added sections:
- Principle II separates native recording prerequisites from deferred user-
  agreement work; no additional legal-policy dialog or server permission is
  required to start recording.
Removed sections:
- External/customer workspace legal-policy prerequisite and the internal-team
  exception; general workspace recording/consent is no longer a start gate.
Template review:
- Active constitution template resolved successfully; its generic scaffold
  contains no participant-notice or workspace legal-policy requirement.
- No template source, feature artifact, application code or public agreement
  is changed by this constitution-only stage.
Follow-up items:
- Follow-up implementation on 2026-09-06 synchronized product-gates, active PRD
  and Feature 200 requirements/plan/contracts/checklists/tasks with Principle II.
  Independent requirements review CHK024/CHK025 passed; historical release and
  validation evidence remains historical.
- Windows obsolete runtime blockers are removed, not replaced with fabricated
  approvals. Current build/test evidence belongs in Feature 200 validation;
  native audio, user-control, access, storage, signing and release checks remain.
- User-agreement wording is deferred to a separate approved legal-document
  task; this amendment neither edits public terms nor changes applicable law.

Amendment B — 2026-09-08, Feature 239 clean restart.
Version change: 6.0.0 -> 7.0.0
Modified principle: III. Plaintext Observability For Internal MVP.
Owner decision: generate full meeting minutes with one model call using the
original draft-meeting-minutes prompt; keep model/config in Langfuse and remove
blocking semantic checks and root-promotion machinery from meeting generation.
Added: single-call generation boundary, structural/reference-only validation,
verbatim generated wording, independent dev/production prompt selection.
Removed: mandatory root/activation/qualification/promotion-event authorization
for runtime generation and publication. Offline optimization remains separate,
synthetic-only, and cannot promote production automatically.
Preserved: approved gateway, upstream credential isolation, exact prompt/config
snapshot, durable response ledger, source/access/deletion fences, independent
observation delivery, existing retry policy and release authorization.
Follow-up before implementation: synchronize product-gates.md and the prompt
control section of prd-voice-layer-final.md; update F239 requirements, design,
reviewer checklist and task/issue ownership for the clean implementation.
No application, production label, gateway, retry or deployment change is made
by this amendment. Historical validation does not qualify the new design.
Template review: the resolved constitution template has no root-promotion
requirement; no versioned template changes are required.

Historical Sync Impact Report
Version change: 5.0.0 -> 6.0.0
Modified principles:
- Visible Consent And User Control: per-application automatic-recording choice
  is now a local three-state client preference (`Всегда`, `Спрашивать`,
  `Никогда`) with `Спрашивать` as the installation default; the server no
  longer authorizes, acknowledges, stores, or controls that preference.
- External AI Boundaries And Prompt Control: exactly one logical Generation
  Call remains authoritative, while Langfuse delivery is explicitly at-least-
  observable rather than falsely claimed exactly-once; ambiguous OTLP delivery
  never repeats inference or uses duplicate ingest as an upsert.
- Spec-Driven Delivery With Testable Gates: high-risk reference-fidelity UX
  replaces the former brand-distance gate and remains subject to accessibility,
  privacy, security, validation and release evidence.
Added sections:
- Automatic-recording preference ownership: prompt remembrance, eight-second
  expiry, bulk application and staged removal of the obsolete server contract
  are defined without weakening visible capture, Stop, consent or storage
  gates.
- Reference-Fidelity Product Design: the product owner explicitly authorizes
  faithful, including literal, reproduction of observable Krisp UX/UI/IA,
  including screen composition, navigation, interaction states, control
  placement and functional visible wording, while requiring independently
  written code and licensed or GRAF-owned assets.
- Prompt-control promotion: clarified that expected-source safety is a composed
  GRAF writer/lock/read-compare/qualification/label-move/read-back/event-binding
  protocol, not a claimed native Langfuse CAS primitive or bare-digest lookup.
Removed sections:
- Original-design and first-glance brand-distance requirements.
Templates requiring updates:
- ✅ reviewed `.specify/templates`; no server-owned automatic-recording
  preference is embedded.
- ✅ updated `docs/agent-guidance/product-gates.md` and
  `docs/prd-voice-layer-final.md` for the local three-state contract.
- ✅ recorded Feature 214 planning in `docs/current-product-status.md` and
  `CHANGELOG.md`; historical release evidence remains unchanged.
- ✅ reviewed `.specify/templates`; no brand-distance requirement is embedded.
- ✅ updated `AGENTS.md`, `docs/agent-guidance/README.md`,
  `docs/agent-guidance/product-gates.md` and
  `docs/agent-guidance/spec-kit-flow.md`.
- ✅ updated `docs/prd-voice-layer-final.md` design and clean-room boundaries.
- ✅ propagated the decision through Feature 183 program, UX checklist and
  Krisp parity artifacts; implementation remains a later approved slice.
- ✅ recorded the amendment in `docs/current-product-status.md` and
  `CHANGELOG.md` without rewriting historical release evidence.
Follow-up items:
- Feature 214 must ship a client that ignores the obsolete server assisted
  auto-start preference before that server field, configuration and tests are
  removed, so older installed clients are not broken mid-rollout.
- Before public release, verify the right to use each third-party asset, font,
  icon, logo and trademark; substitute independently created or licensed assets
  where that right is absent. Functional UI labels and interaction microcopy
  are expressly permitted to match the approved reference literally, while
  GRAF legal, consent, privacy, plan/pricing and marketing claims remain
  independently truthful.
- Preserve metadata-only research evidence in git and keep private Krisp
  screenshots/meeting content in the approved local evidence boundary.
-->
# 2brain Rec Constitution

## Core Principles

### I. Capture-First MVP Integrity

2brain Rec MUST deliver the MVP through the safest native macOS capture path
that can reliably produce separate local microphone and incoming/system-audio
tracks without overheating, hanging CoreAudio, hiding capture, or requiring
fragile meeting-app routing. The MVP capture path is system-audio-first:
Screen/System Audio capture for incoming audio plus explicit microphone capture
for the local speaker. The superseded separate routing implementation is
removed and
MUST NOT be packaged, started, repaired, or used as a fallback. Future advanced
routing requires a new approved architecture, safety case, packaging model,
rollback plan, and validation slice.

Capture implementation, permission model, installer/signing behavior, update,
rollback, repair, degraded-state behavior, and QA matrix MUST be approved
before Phase 0 coding starts. Features that touch capture, recording integrity,
buffering, permissions, screen/system audio, microphone capture, or future
advanced-routing UX MUST define measurable latency, dropout, track alignment,
authorization, recovery, and degraded-state requirements.

Rationale: capture integrity is the product. The prior separate-routing path
produced repeated CoreAudio hangs and CPU runaway during `019` validation. If
the audio layer is unreliable, silent, looped, overheated, or opaque,
downstream transcription and notes cannot be trusted.

### II. Visible Capture And User Control

Active capture MUST always have a persistent local visible indicator and a
one-action stop path. The product MUST NOT provide user or admin settings that
make active capture invisible. Manual start MUST remain available whenever
native capture prerequisites are satisfied; one-action Stop MUST remain
available throughout active capture, including after a prerequisite fails.

The approved target-scoped automatic-recording flow is a required product
capability, not removable legacy. Settings MUST expose the complete allowlist
of verified native meeting applications. Each application MUST have exactly
one explicit, reversible local preference: `Всегда`, `Спрашивать` or `Никогда`.
The installation default MUST be `Спрашивать`. A bulk control MAY apply one of
these values to all currently known applications, but MUST NOT create a fourth
global state or authorize arbitrary system audio.

For `Спрашивать`, the product MUST show a visible prompt with the designed
eight-second countdown and start the current recording when the countdown
expires. An explicit start begins immediately; an explicit refusal suppresses
the current recording. `Запомнить выбор` MUST change the local application
preference only after an explicit action: start maps to `Всегда`, refusal maps
to `Никогда`, and no checked remembrance leaves the setting unchanged.
`Всегда` MAY start without a prompt and `Никогда` MUST neither start nor show a
prompt. Every setting change MUST be visible and reversible in settings.

The per-application preference and prompt remembrance MUST be owned entirely by
the desktop client. The server MUST NOT authorize, acknowledge, store, or be
required to read or update these three states. Server connectivity and the
obsolete assisted-auto-start policy/acknowledgement MUST NOT be prerequisites
for a locally allowed start. Automatic start MUST still pass current meeting
confidence, approved-target, microphone/system-audio authorization, local
storage, suppression, visible indicator, and one-action Stop gates.
A cleanup, refactor, or UX simplification MUST NOT
remove the timer, three-state application choice, remembrance control, or
application allowlist. Removing or narrowing this contract requires a new
approved Spec Kit feature, compatibility and migration notes, updated tests,
and an explicit product-owner decision.

Automatic recording MUST be limited to approved meeting targets or explicit
user-selected capture scopes and MUST NOT start from arbitrary system audio,
media playback, notifications, music, videos, or non-approved apps.

Manual recording, transcript-only capture and target-scoped automatic start
MUST NOT require workspace jurisdiction/notice/legal-policy setup, an
administrator's legal approval, participant-notice declarations, or collection
or verification of a legal basis or participant consent. Missing such data
MUST NOT block starting or continuing capture. This rule applies equally to
internal-team and external/customer workspaces on macOS and Windows. Clients
MUST NOT add a legal-confirmation dialog or depend on a server recording-policy
acknowledgement before capture. Obsolete checks MUST be removed, not satisfied
by fabricated consent records or policy approvals.

Legal-basis, participant-notification and consent obligations belong to
separately approved user-agreement work, not this constitution's capture
prerequisites. This separation does not change applicable law or establish
that any participant was notified or consented. It MUST NOT weaken operating-
system permissions, the local three-state recording choice, approved-target
verification, visible capture, one-action Stop, authentication, workspace data
access, storage integrity, external-data boundaries or truthful deletion.

Rationale: botless capture is powerful and sensitive. Trust depends on visible
state, immediate control and explicit local recording preferences. Recording
readiness MUST reflect actual native capability, not an unimplemented legal-
policy setup or a platform-specific approval workflow.

### III. Plaintext Observability For Internal MVP

2brain Rec-owned meeting data MUST remain in configured owner-controlled
infrastructure by default. An external SaaS dependency MAY be used only after
an explicit approved feature or constitution decision defines its destination,
region, data classes, secret custody, timeout/failure behavior, retention,
deletion limits, and rollback. MediaScribe remains an owner-controlled internal
dependency. Langfuse Cloud EU is an approved external dependency for
internal-MVP AI observability and prompt control and MUST remain configurable
and explicitly allowlisted for every deployment.

AI notes that require transcript content MUST leave GRAF only through an
owner-controlled, explicitly allowlisted LiteLLM gateway. GRAF MUST NOT contain
direct provider-specific credentials or direct provider endpoints. Each
LiteLLM route that may receive meeting content MUST be explicitly approved by
the deployment operator with its destination, data class, retention/deletion
limits, and rollback recorded. Langfuse Prompt Config MUST be the single
editable authority for the prompt, selected LiteLLM model route, allowlisted
request-level generation settings, and structured-output schema. GRAF MUST
validate and atomically pin an exact promoted prompt/config version before
model execution. Changing the selected model route or generation settings MUST
be possible through a promoted Langfuse version without workflow-code changes.
LiteLLM remains authoritative only for mapping that selected route to an
approved upstream provider and for upstream secret custody. The application
MUST preserve both the selected route and the actual provider/model provenance
returned by the gateway when available.

Desktop clients MUST never send audio directly to MediaScribe and MUST never
store MediaScribe credentials. Secrets, API keys, passwords, device tokens,
upload tokens, signed-URL secrets, and live credential paths MUST NOT be
committed, logged, exposed in diagnostics, embedded in images, or shipped to
clients.

For every completed model call whose response reaches GRAF, exactly one logical
Generation Call and one intended Langfuse `generation` delivery identity MUST
bind the exact compiled logical model request, the complete pinned canonical
transcript revision, the raw model response, and the locally validated result.
The surrounding AI workflow observations MAY contain the same plaintext
meeting/model content when it makes the execution easier to debug. GRAF MUST
NOT redact, mask, truncate, encrypt, or delete this observability content.

Langfuse/OTLP delivery MUST NOT be represented as an exactly-once guarantee or
as an idempotent upsert: re-ingesting an accepted span with the same ID may
create duplicate observations. One sole observability publisher MUST therefore
record `delivery_pending`, `delivery_confirmed`, or `delivery_ambiguous`; it MAY
retry only when failure before export is proven. If acceptance may have
occurred, it MUST preserve the local ledger, reconcile by the stable
Generation Call identity, and MUST NOT blindly re-export or repeat inference.
Any physical duplicates are transport defects and MUST be collapsed by
Generation Call identity before evaluation or annotation. Candidate readiness
MUST NOT wait for confirmation. Meeting deletion MUST NOT cancel or suppress
delivery accounting for a completed retained call. A call that may have left GRAF but
crashes before its response is durably captured MUST be reported as `ambiguous`;
GRAF MUST NOT fabricate missing content or claim exactly-once provider egress.
Langfuse MUST NOT become the source of truth for meeting, workflow, acceptance,
or deletion state.

Outcome-generation Temporal History MUST contain the complete pinned canonical
transcript in plaintext. The workflow MAY use deterministic plaintext chunks
to remain below Temporal request, transaction, and History limits, and those
chunks MUST reconstruct the complete transcript without omission. GRAF MUST NOT
install a transcript PayloadCodec, application-layer encryption, masking,
redaction, or workflow-history deletion for the internal MVP. Workflow inputs,
activity inputs/results, and failure details MAY contain full meeting/model
content when required for execution or debugging. Search Attributes and Memo
MUST stay bounded, low-cardinality operational fields because they are indexes,
not transcript storage. Observability retention is controlled by the operator's
Langfuse and Temporal configuration; GRAF MUST NOT shorten it or delete traces
or histories when a meeting is deleted.

Runtime credentials, API keys, authorization headers, cookies, passwords,
signed-URL secrets, and raw audio are not model inputs and MUST NOT be
deliberately attached as observability attributes. This rule does not authorize
content-changing transcript filters: the canonical transcript remains complete
and verbatim even when spoken text resembles a credential. The application MUST
select the relevant transcript/model fields explicitly, without a redaction or
masking pipeline. Recording and transcription MUST continue when Langfuse is
unavailable; trace export MAY retry with deterministic identity and MUST NOT
repeat a completed model call.

Prompt-control failure MAY use only an exact, integrity-checked last-known-good
export of a previously promoted Langfuse prompt/config version. If neither
Langfuse nor that verified snapshot is available, recording and transcription
MUST continue while AI generation waits in a truthful bounded dependency state;
GRAF MUST NOT invent or silently substitute model settings from code.

Meeting-minutes generation MUST use the existing durable workflow with one
logical model generation stage over the complete pinned transcript. It MUST
NOT require preliminary model extraction, an additional model judge, semantic
quality rejection after generation, or a root/activation/qualification/
promotion-event authorization chain. Existing provider retry policy remains
unchanged; one logical stage is not a claim of exactly-once network delivery.
Before publishing, GRAF MUST validate the response structure, references to the
pinned source and current access/source/deletion state. It MUST NOT rewrite
generated wording, infer owners or deadlines, or silently repair evidence.
Canonical timestamps and navigation targets MUST come from GRAF's pinned
transcript, not invented model times or URLs. Quality evaluation belongs before
release and outside the production generation path.

The original owner-approved draft-meeting-minutes instruction is the editorial
baseline for Feature 239. Its runtime text, model route, supported request
parameters and response schema MUST be managed as one versioned Langfuse
prompt/config. Technical output/reference instructions MAY adapt the transport
without replacing that editorial baseline. Each attempt MUST pin the exact
numeric version, text, config and integrity hash once; later label changes MUST
NOT change an in-flight attempt. GRAF MUST NOT impose a separate model allowlist
or silently add model parameters missing from the approved config. Gateway
destination authorization, credential isolation and technical input validation
remain mandatory.

Development evaluation MUST select its own Langfuse label or exact numeric
version and MUST NOT move or fall back to the production label. Production
selection uses the deployment-operator-approved production label. A verified
last-known-good snapshot MUST match the selected prompt and deployment label;
an unavailable development prompt cannot authorize a production snapshot.
Workspace administrators MUST NOT control project-global prompt labels.
Production movement requires explicit deployment-operator approval, evaluation
of the exact target prompt/config and exact numeric read-back. Langfuse label
mutation MUST NOT be described as native compare-and-set. These release-time
checks MUST NOT become a per-generation external qualification dependency.

Prompt optimization MUST remain durable work outside meeting generation.
Optimizers MAY publish exact numeric candidate versions and evaluation evidence,
but MUST NOT move production automatically. Feature 121 optimization remains
synthetic-only. Synthetic observations and histories MAY contain complete
plaintext inputs, outputs, judge feedback and optimizer state. Using real
meetings for optimization remains a separate product decision; manually
evaluating meeting minutes under an approved feature is not authorization for
automated training or optimization on those meetings.

Rationale: during the internal MVP, complete debuggability is more valuable
than building a security subsystem before the product flow stabilizes. The
operator owns the Langfuse, LiteLLM, and Temporal environments and explicitly
accepts plaintext observability content there.

### IV. Deletion Truth And Lifecycle Accounting

Deletion language MUST be truthful about what 2brain Rec controls. Product copy
MUST NOT promise universal erasure outside controlled storage. Preferred wording
is: "Delete this meeting everywhere 2brain Rec controls."

Every feature that creates, transforms, exports, observes, or caches meeting
content MUST register lifecycle artifacts for truthful accounting. Deletion
reports MUST distinguish active GRAF server purge, local desktop purge, backup
expiry, MediaScribe dependency state, and unreachable clients. They MUST also
state that the GRAF Generation Call ledger, Langfuse observations, and Temporal
History are retained under the operator's observability policy and are not
deleted by meeting deletion. The product MUST NOT present these retained
observability copies as a failed GRAF purge.

Rationale: deletion is not a button; it is a cross-system lifecycle promise.
Precise status is safer than broad claims that the system cannot prove.

### V. Public macOS Distribution And Update Integrity

Every public macOS application and installer package MUST use an Apple-issued
Developer ID Application or Developer ID Installer identity as applicable,
hardened runtime, a secure timestamp, successful Apple notarization, a valid
staple, and Gatekeeper acceptance before publication. Public `/download`,
GitHub Release assets, versioned update archives, and the live Sparkle feed MUST
not contain an ad-hoc, local self-signed, or owner-only artifact.

The ordinary Sparkle update path MUST preserve the same bundle identifier,
Developer ID team, designated-requirement compatibility, public feed, and
Sparkle trust generation. A migration from a legacy local/self-signed client
to Developer ID MUST use a separately labelled, notarized `.pkg` bootstrap and
MUST keep the old appcast unchanged until an explicit migration validator has
proved the transition safe. The first Developer ID bootstrap MUST NOT be
represented as an ordinary in-app update.

Release scripts and documentation MUST fail closed when a local/self-signed
identity is selected for a public lane. Local or ad-hoc signing MAY remain only
in isolated development fixtures and historical metadata-only receipts, never
as an active release instruction or public fallback.

Rationale: macOS signing identity is part of application continuity and
permission retention. Publishing a local signature as if it were a public
update can strand installed clients, trigger unexpected permission prompts, or
weaken Gatekeeper trust.

### VI. Spec-Driven Delivery With Testable Gates

All work MUST start by selecting an explicit risk/validation lane. Significant
work MUST follow Spec Kit: constitution, specify, clarify, plan, checklist when
risk warrants it, tasks, analyze, then implement. Low-risk direct changes MAY
skip new Spec Kit artifacts only when they do not touch high-risk areas and the
scoped validation is recorded in the final response or pull request.
Specifications MUST be user-value focused and testable. Plans MUST pass the
constitution check before Phase 0 research and again after Phase 1 design. Tasks
MUST be grouped by independently testable user stories and include exact file
paths.

High-risk features MUST run `$speckit-clarify`, `$speckit-checklist`, and
`$speckit-analyze` before implementation. High-risk includes capture/audio,
recording start behavior, privacy, auth, secrets, MediaScribe, Langfuse, MinIO,
Postgres, Temporal, Docker, retention, deletion, diagnostics, tray/widget,
onboarding, admin, and reference-fidelity UX. If lane selection is unclear, choose
the stricter lane.

Rationale: this product has privacy, capture, and data-lifecycle risk. The work
must be decomposed into reviewable artifacts before code.

### VII. Reference-Fidelity Product Design

The product owner explicitly authorizes GRAF to reproduce the observable
Krisp user experience, user interface and information architecture as closely
as product quality requires. This authorization includes screen composition,
navigation, hierarchy, interaction sequences, control placement, component
geometry, loading/error/empty states, visible labels and wording, colors,
typography and icon treatment observed through ordinary black-box use. A
first-glance visual difference from Krisp is not a release requirement.
Literal reproduction of those observable elements and of functional UI labels
or interaction microcopy is expressly permitted; no paraphrase, redesign or
brand-distance rewrite is required merely because the result matches Krisp.

Reference fidelity MUST NOT weaken GRAF's own accessibility, localization,
privacy, user control, security, deletion truth, platform integrity or error-state
requirements. A documented deviation is required when literal reproduction
would copy a known defect, create misleading state, violate an applicable GRAF
gate, or prevent WCAG 2.2 AA and equivalent embedded-macOS operation.

All implementation code MUST be independently written. No competitor source
code, extracted application assets, binaries, private APIs, secrets, model
behavior or private user content may be copied or reused into GRAF. Screenshots
and research notes containing private data remain outside git and are research
evidence, not distributable assets; committed research documents MUST contain
only independently described behavior, layout geometry, and clean-room GRAF
contracts rather than verbatim third-party code or private user data.
Functional visible labels and interaction microcopy observed through ordinary
use MAY be reproduced literally under this principle. Logos, trademarks, fonts,
icons, illustrations and other third-party assets MAY ship only when GRAF has a
documented right to use them; otherwise the implementation MUST recreate the
required function and visual role with GRAF-owned or properly licensed
material. Krisp-specific legal notices, consent/privacy statements, plan or
pricing terms and marketing claims MUST NOT be copied where they would be untrue
or inapplicable to GRAF.

Ordinary black-box product inspection, metadata-only installed-app inspection,
and read-only local inspection or reverse-engineering research of the installed
Krisp client's packaged frontend/app bundles (such as Electron `app.asar`
structure and observable client modules) are permitted as UX/UI/IA and
behavioral research to understand how components, state transitions, and
interactions are designed. Circumvention remains strictly prohibited: research
MUST NOT bypass authentication, licensing, DRM, paywalls, OS permissions, or
access controls, modify/patch third-party binaries, or send unauthorized direct
requests to Krisp's private backend APIs.

Rationale: the product decision is to use a proven interaction model instead
of requiring design novelty for its own sake—and to allow deep clean-room study
of how the reference client behaves internally—while preserving independent
GRAF implementation, legal provenance, and all trust-critical product gates.

## Product And Platform Constraints

- MVP target platform is macOS with Apple Silicon required.
- Windows is a later platform after macOS launch and MUST NOT be represented as
  MVP-supported.
- Platform capture and routing must be implemented on native OS primitives first
  for each operating system slice; cross-platform abstractions may be used only
  where they do not own capture authorization, real-time audio capture, local
  recording truth, permission flows, or installer signing/notarization.
- For the MVP, this means Swift/Cocoa/ScreenCaptureKit/AVFoundation/Core Audio
  where appropriate for the macOS app. The removed routing implementation is
  not a dormant option. Any future advanced routing requires a new approved
  spec, implementation, safety gate, packaging model, and rollback plan.
- MVP server target is `2brain.dev` with public URL `https://rec.2brain.pro`.
- `2brain_rec`-owned infrastructure MUST run in Docker containers for MVP.
- Dedicated Postgres and MinIO are required for `2brain_rec`.
- Temporal is the selected durable workflow engine for MVP workflows unless the
  constitution is amended.
- MediaScribe at `https://mediascribe.2brain.pro` is the MVP STT dependency.
- An owner-controlled, explicitly allowlisted LiteLLM deployment is the MVP LLM
  gateway for content-bearing notes generation. Application workers MUST use
  its OpenAI-compatible contract and MUST NOT call upstream model providers
  directly.
- A private Langfuse Cloud EU project at `https://cloud.langfuse.com` is the
  approved internal-MVP LLM observability and prompt-control dependency; public
  trace publishing MUST remain disabled, and self-hosted/customer deployments
  MUST configure and allowlist their own approved destination.
- Langfuse observations retain the complete plaintext transcript, logical
  request, raw model response, and validated result for internal-MVP debugging.
- Temporal History retains the complete plaintext transcript and may naturally
  retain other workflow/model content; the exact full request/response/result is
  guaranteed in Langfuse and the Generation Call ledger rather than duplicated
  deliberately. Deterministic plaintext chunks keep payloads within Temporal
  limits. No transcript codec or application-layer encryption is used.
- GRAF does not redact, mask, truncate, or delete Langfuse or Temporal
  observability content. Their retention is operator-managed.
- Langfuse Prompt Config is the versioned authority for prompt text, selected
  LiteLLM model route, request-level generation settings, and structured-output
  schema. LiteLLM owns upstream routing and secrets, not product model policy.
- Durable model calls and offline prompt-optimization runs use Temporal.
  Protected production prompt labels require explicit deployment-operator promotion after
  evaluation; optimization never auto-promotes.
- Default storage mode retains audio plus transcript; transcript-only mode is
  required.
- User deletion deletes the whole meeting in MVP; partial artifact deletion is
  deferred unless explicitly specified.
- UI MAY faithfully and literally reproduce the approved observable Krisp
  reference, including functional visible wording. Release review verifies
  reference fidelity, documented deviations, accessibility and third-party
  asset provenance; it does not require visual or textual brand distance.

## Development Workflow And Quality Gates

Required sequence for significant product/code work:

1. `$speckit-constitution` when governance changes are needed.
2. `$speckit-specify` for each feature or architectural slice.
3. `$speckit-clarify` before planning unless the slice is trivial and low risk.
4. `$speckit-plan` to produce plan, research, data model, contracts, quickstart.
5. `$speckit-checklist` for requirement-quality gates on high-risk areas.
6. `$speckit-tasks` to produce dependency-ordered, story-scoped tasks.
7. `$speckit-analyze` to detect cross-artifact issues before implementation.
8. `$speckit-implement` only after blockers are resolved.

Low-risk direct lanes are allowed for read-only investigation, mechanical
documentation, and tiny code changes only when applicable product gates are
unchanged. They still require the smallest relevant validation, and they MUST
escalate to the full sequence if they touch a high-risk domain or shared
behavior. Process/governance surfaces such as `AGENTS.md`, constitution,
`docs/agent-guidance/`, Spec Kit templates, PR templates, release policy, and
bootstrap/extension tooling are not docs-only unless the edit is strictly
typo/link-only.

Required quality gates:

- Every implementation records the selected validation lane and why it is
  sufficient.
- Before implementation of any active slice with a reviewer-owned checklist,
  an independent read-only reviewer agent MUST be started automatically without
  waiting for separate user confirmation. The reviewer MUST inspect the
  checklist, specification, plan, tasks, constitution and required guidance,
  mark `[x]` only items supported by concrete evidence, leave unsupported items
  unchecked with reasons, reread the checklist and report checked/unchecked
  totals. The reviewer may modify only the checklist and a separate review
  report; it MUST NOT modify code, specification, plan, tasks, constitution,
  pull requests, GitHub state, commits, releases or deployments. A failed or
  unverifiable review leaves the checklist gate unsatisfied.
- No implementation starts with unresolved critical Spec Kit analyze findings.
- No implementation starts with unresolved constitution violations.
- Capture features require permission, system-audio, microphone, track
  alignment, no-overheat, and local recording truth gates.
- A new advanced-routing architecture, if proposed, requires its own QA matrix,
  installer/recovery gates where applicable, Core Audio safety/resource gates,
  and rollback evidence before it can affect product behavior.
- Data features require artifact lifecycle, retention, deletion, and audit gates.
- External dependency features require egress, secret, timeout, failure, and
  retention/deletion gates.
- UI features require visible-state, accessibility, localization,
  reference-fidelity and third-party asset-provenance gates; literal functional
  reference wording is allowed and is not itself a provenance failure.
- Deployment features require Docker secrets, health checks, backups, restore,
  rollback, log redaction, and disk-full behavior.
- Production deployment runs only when a release/deploy gate is explicitly met.

## Governance

This constitution supersedes conflicting guidance in specs, plans, tasks,
implementation notes, and ad hoc instructions. If a lower-level artifact
conflicts with this constitution, the artifact MUST be corrected or the
constitution MUST be explicitly amended first.

Amendment procedure:

- Amendments MUST update this file and include a Sync Impact Report.
- Amendments MUST update dependent templates when they change required gates or
  artifact structure.
- Versioning follows semantic versioning:
  - MAJOR for removing or redefining core principles.
  - MINOR for adding principles, sections, or material governance requirements.
  - PATCH for clarifications that do not change obligations.
- Every feature plan MUST perform a constitution check before Phase 0 research
  and after Phase 1 design.
- Every implementation review MUST verify that tasks and code preserve the
  applicable constitution gates.

**Version**: 7.2.0 | **Ratified**: 2026-05-27 | **Last Amended**: 2026-12-20
