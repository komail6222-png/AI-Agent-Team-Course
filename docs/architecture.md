# Application architecture and implementation assumptions

## Interactive storefront profile (13 October 2026)

Migration 0004 persists the explicit collection/storefront choice, retaining existing projects as collection. Planning produces separate requirements/design for human approval. Development requests a typed `StorefrontSpec`, validates every requirement ID and unsupported scope, then compiles a reviewed WSGI/JavaScript/CSS app and original SVG covers. Quality runs independent backend checks in restricted Docker and reviews guides against tested source. There is no additional agent.

The storefront includes search/filter/sort and details, persistent JSON cart/favourites/orders, integer-cent server totals, stock/quantity validation and DEMO checkout. No accounts or real payment. ZIP contains complete frontend/backend/spec/tests and evidence; browser verification complements backend checks.

A capability-scoped gateway on loopback port 8002 serves hash-verified reviewed assets and delegates API execution to the non-root network-free Docker bridge. It exposes no controller endpoints. CSP restricts connections/assets; origin checks reject foreign mutations; browser origin isolation prevents parent/controller access on 8000. Preview requires passing executed tests, source hashes and exact reviewed scaffold equality. No generated Python executes on the host. Store sessions are bounded to one hour/240 API requests; container/disk/memory bounds are unchanged. Legacy collection previews remain script-free.

The authoritative SPMP defines Planning, Development and Quality. The older Idea/Proposal five-agent structure is consolidated; orchestration, providers, persistence and sandboxing remain infrastructure. Original DOCX files are preserved byte-for-byte.

## Components

New Planning contracts also carry requirement capability traces; see
[mapping validation and evidence](requirement-mapping.md). `app/traceability.py` validates
complete IDs and concrete collection/field/capability targets. Optional trace metadata is
compiled/exported only for opted-in contracts, preserving legacy source bytes. Fixed
trace exceptions can provide bounded provider-retry feedback; input caps are rechecked
before reservation and raw model values are never forwarded as validation advice.

New general designs also use an opt-in typed `experience-v1` contract (required by
the new Planning design schema, optional for legacy stored designs). It defines the
audience, primary goal/action, workspace/portal/catalogue navigation, domain labels,
empty states and up to three text-only home sections. Actions must target actual
collections; every collection is labeled exactly once. Reviewed extension assets
compose the interface over the existing backend and preserve the original runtime
bytes when absent. Optional assets are served through explicit static paths and
checked by generated acceptance tests. Model content is rendered as text only.

Reviewed expertise packs and read-only local model diagnostics are described in
[agent expertise](agent-expertise.md). Pack selection occurs before input/attempt
checks and records exact revisions/hashes in run-linked evidence. No executable
skill installation or model-weight training occurs. Public hosting remains a later,
separate architecture phase with blockers in [deployment preparation](../deploy/README.md).

The bilingual workspace adds English/Arabic UI chrome and RTL layout without rewriting approved plans, user messages or generated source. Planning conversations submit version-bound revision feedback; the next Planning context includes the latest previous plan and up to three prior feedback entries. Conversations display up to six recorded versions. Version comparison reads only project-scoped historical snapshots and renders requirement/design differences as text.

`Plan.clarifications` carries unresolved issues. General Planning performs one internal `planning_review` model call after structural contract checks; this is the Planning identity, not an additional agent. Explicit English brief facts constrain requested choices, seed policy, optional fields and uniqueness. A deterministic check catches unique-name acceptance rules inconsistent with the typed contract. Questions and findings block both approval and generation. The model review is fallible and is not proof of semantic correctness. One exact known scope-exclusion sentence moves intact to limitations. Two literal Planning-owned design-rationale request forms can be answered only by the matching typed theme/typography/density rationale; the original request and answer remain in assumptions. Different or mixed business questions remain blocked. Other answered questions need a validated exact quote from current user input; unresolved questions still block a model's ready verdict.

The direct requirements editor accepts descriptions/acceptance criteria with existing stable IDs, validates the current version and contract, creates a new plan/run/digest and requires fresh approvals. It preserves prior outputs and sends no model request. Adding/removing requirement IDs still requires Planning. Deterministically resolved requirement/design findings are recalculated; unrelated unresolved questions remain. No database migration or approved-source/template rewrite was required.

The general `application` profile uses `app/web_application.py` and the reviewed templates in `app/templates/application`. Planning selects an `application-v1` contract with up to four ordered collections, eight fields per collection, relationships, layouts and explicit constraints. It embeds the contract in the separate design before approval. Development receives the actual runtime capabilities, reviews coverage, and compiles that exact contract; it cannot silently select a new theme, fields or uniqueness rules after approval. Explicit optional fields, theme and seed/uniqueness restrictions have additional compiler checks. Natural-language fidelity still needs review.

The contract editor validates a human clarification transactionally, creates a new plan/run/digest, preserves prior artifacts and approvals, and requires fresh approval. It sends no model request. Unsupported or contradictory designs stop with visible errors; Planning gets at most one internal correction. Quality executes backend acceptance tests in Docker and only then reviews guides against the exact emitted files. The application runtime provides actual WSGI mutations, JSON persistence, numeric/relationship validation, uniqueness, reference-protected deletion, CSV and a reviewed responsive frontend. Preview verifies the entire emitted source set against this runtime before permitting scripts on port 8002. Delete confirmation uses an accessible HTML dialog compatible with the sandbox; no relaxation of CSP is needed.

- `app/main.py`: local FastAPI API, static responsive web workspace, origin/host checks and actionable errors.
- `app/agents.py` and `app/prompts.py`: exactly three product agents; prompts separated from orchestration/UI.
- `app/workflow.py`: LangGraph build/test/repair/documentation routing.
- `app/service.py`: persisted project lifecycle, approval/version validation, request idempotency, checkpoints and bounded retries.
- `app/db.py`: MySQL tables for projects, runs, plans, approvals, events/agent outputs, Quality attempts, artifact metadata and provider calls.
- `app/artifacts.py`: portable relative path validation, immutable source checkpoints, SHA-256 verification and ZIP export.
- `app/providers.py`: deterministic mock and real OpenAI adapter; Pydantic validates every model output.
- `app/sandbox.py` and `sandbox/`: disposable non-root Linux Docker execution, never a host-execution fallback.

## State and approval rules

Planning → awaiting approval → queued → generating → testing → documenting → completed.
Failed tests route testing → repairing → testing; blocked runtime routes testing → blocked. Invalid output, interrupted work or exhausted repairs routes to needs-review.

The maximum of two repair cycles means **one initial generation and test, followed by at most two Development corrections, each followed by another Quality test**. Therefore there are at most three generated-source checkpoints and three failing test attempts. Model API retry attempts are not code repair cycles. Runtime unavailability does not consume a repair; resuming a blocked test preserves the attempt. Needs-review after exhaustion cannot restart the same plan to reset the limit: a human must request/review/approve a new plan version.

Each plan contains requirements and a separate design. The UI requires separate confirmation checkboxes, recording two approval rows tied to the same exact version and SHA-256 digest. Revisions retain old approvals for audit but create a new run/version, so previous approvals cannot authorize new code. Active runs cannot be revised mid-execution. Unique request keys reject duplicate creates with conflicting payloads; repeated build requests return the existing run. MySQL row locks and transactions protect database decisions, and a single execution worker serializes API budget reservations and build execution.

The database plus immutable artifact directories are the recovery checkpoint. On process restart active operations become needs-review, avoiding an automatic replay or false success. Old runs remain audited. Back up both MySQL and `.local/artifacts`; database-only backup cannot restore source files. Transactional source/database storage is not distributed: a crash between disk write and metadata commit may leave an orphan directory; this cannot be presented as completed, and the new plan/run avoids overwriting it.

## Deliberate scope choices and unresolved conflicts

- Web UI was requested by the build instructions; FastAPI with plain HTML/CSS/JavaScript is the smallest coherent web stack. The original documents do not prescribe a UI framework.
- Generated prototypes are currently Python standard-library CLI tools or small WSGI/HTTP web apps. External dependencies, arbitrary package installation, production deployment and live-system modification are excluded from this first implementation. Dependency-heavy ideas must be narrowed in the plan or handled as future scope changes.
- Mock mode deliberately produces a task tracker for either supported type and records revision feedback without interpreting it. It is clearly labeled in UI, plan assumptions and exported status; it is not live AI verification.
- OpenAI is the initial real provider. Gemini and Claude are optional in the documents; adding them is unnecessary for this scoped implementation. Credentials and spending agreement are still needed for live evaluation.
- SQLite is only an explicitly enabled preview/test double (`LOCAL_PREVIEW=true`), visibly labeled. Default application persistence is MySQL; no silent fallback occurs on connection failure.
- This is a single local operator workspace, bound to localhost, with one application process/worker. It has no authentication or production multi-user authorization. Do not expose it externally. Multi-process scheduling would require durable worker leases and distributed budget locking before support could be claimed.
- Docker limits improve isolation but are not a formal hostile-code security guarantee. Generated acceptance tests can be incomplete; human review and independently curated acceptance samples remain necessary before academic acceptance claims.
- The user's request authorizes implementation now, before the SPMP's estimated final implementation start on 15 November. Course milestones remain unchanged; implementation evidence supports SRS/feasibility/SDD review without asserting supervisor acceptance. No final submission date is invented.

## API reliability and live evaluation

Requests have bounded timeouts/retries; invalid outputs never pass into generation or final guides. Model call attempts are reserved persistently before execution and counted across the database; setting `LIVE_CALL_LIMIT=0` blocks live calls. Maximum completion tokens are bounded. This is a call cap, not an automatic dollar-price calculator: agree an appropriate call cap, model and financial budget, and configure the provider account's budget controls before paid evaluation. Actual successful usage and latency are logged without credentials or raw provider errors. Record provider/model version and fixed sample input in evaluation evidence.

The initial OpenAI adapter uses Chat Completions JSON mode and explicit JSON instructions, then validates against Pydantic schemas. JSON mode alone does not guarantee schema conformance; local validation and bounded retries supply that gate, including invalid/truncated JSON. Token usage from received responses is retained even when local parsing fails. See [official OpenAI documentation on structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs) and [the request reference](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create). This documentation review is not a live API test.

On Windows with the WSL backend, the server/test/migration process keeps a hidden WSL client alive while using Linux services; otherwise WSL idle shutdown can interrupt localhost MySQL forwarding. Database startup has a bounded readiness wait; SQL connections/reads/writes have timeouts. The helper stops only its own keep-alive client when finished.
