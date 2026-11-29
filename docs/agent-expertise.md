# Reviewed agent expertise and local web studio

The application selects versioned instruction packs for each inference stage. Planning
receives product discovery and contract engineering; web work also receives the
frontend-design adapter. Development receives contract engineering and, for web work,
frontend design. Quality receives acceptance testing and guide-review instructions.
The catalog is visible through **Agent studio** in the workspace header.

The frontend material was reviewed from Anthropic's public skills repository and is
pinned to revision `41bbe19d1a1a7eaab5e7bb9050a417e5c6cffc8f`. Original reference text,
Apache-2.0 license and a bounded project adapter are bundled. See
[`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md). The format follows
[Agent Skills](https://agentskills.io/specification); the runtime loader is local
project code, not an external autonomous tool runner.

Each pack/file is allowlisted in `app/skill_packs/manifest.json` with a SHA-256 hash.
Unknown roles, altered content, escaping paths and oversized guidance fail closed.
Only relevant text is loaded; no runtime downloads, tool grants, scripts or additional
agent identities are introduced. Provider input caps still apply without truncation.
The registry digest, selected pack revisions and instruction hashes are stored in
run-linked events and included in `AGENT_EVIDENCE.json`. Older runs with no pack
records are not retroactively labeled as skill-assisted.

This is inference-time guidance and agent background. Model weights are unchanged.
No claim is made that a downloaded skill guarantees originality or correctness.
Approved requirements/design, schemas, repair limits and actual Quality evidence
remain authoritative. New skill instructions cannot revise an approved contract.

## Distinct web presentations

New general-application designs may include a typed `presentation-v1` object inside
the approved application contract. It selects editorial/service/product/playful
styling, humanist/serif/geometric local font roles, comfortable/compact density and
an audience-specific rationale. The compiler emits reviewed CSS only; arbitrary
CSS, remote fonts/scripts and new dependencies are not accepted.

The design view shows these choices before approval. **Edit application contract**
offers friendly presentation controls; **Apply visual choices to draft** changes
only the editor. Saving creates a fresh version and requires both approvals again.
If the presentation object is absent, the legacy application source/JSON/runtime
remain unchanged. Existing approved projects are not silently restyled.

Planning writes the presentation rationale. A narrowly recognized request asking for
the exact typed theme/typography/density rationale can be answered from that design
without another inference; the original request and answer are retained in assumptions.
Other questions, different choices, combined business questions and designs without
typed presentation evidence remain blocked. Applying this to an old plan uses a fresh
contract revision and never reuses old approvals or rewrites its history.
Pinned pack files use LF checkouts through `.gitattributes` so exact-byte hashes stay
portable on Windows and Linux.

Different page/field/relationship/layout choices still come from the idea and the
approved typed contract. Presentation variants expand visual expression; they do
not expand support to arbitrary production applications, accounts or payments.

## Idea-specific experiences

New AI Planning designs require an `experience-v1` object in the design-stage schema.
It describes the audience and primary goal, selects workspace/portal/catalogue
composition, and points the main browse/create action at a real collection. Every
collection gets domain-specific singular/create/empty-state copy. Up to three
plain-text informational sections support the brief without scripts, arbitrary links
or invented business operations. Counts are optional, rather than the default focus.

The compiler validates targets and complete label coverage, adds reviewed local
`experience.js`/`experience.css` and extends only the exact static route allowlist.
New generated acceptance checks verify these optional assets as well as real backend
operations. Preview verifies the complete approved source set and hashes as before.
Model-authored copy uses `textContent`; markup-looking text is inert. Required empty
relationships lead to the right collection before a form can be opened.

Legacy designs without experience remain byte-for-byte reproducible. A deliberate
contract revision can opt in, preserving history and requiring both approvals again.
Presentation and experience add interaction choices to the general engine; they are
not application agent identities or unrestricted custom business-logic generation.

## Local AI behavior

The verified machine has approximately 16 GB system RAM and an RTX 5060 Laptop GPU
with approximately 8 GB VRAM. On 2 November the local configuration was explicitly
switched from `qwen2.5-coder:7b` to the already installed `qwen3:8b` (Q4_K_M) for
evaluation. No model download or cloud request was needed. Metadata observed the
8.2B model loaded entirely on the GPU with 8,192-token allocated context. This is
an observed execution configuration, not proof of better reasoning for every idea.
Agent studio reports installed/loaded state, model digest/quantization and observed
GPU fraction/context when the model is loaded. Diagnostics read loopback metadata
only and cache for ten seconds; they do not generate text or consume attempt slots.

Ollama structured outputs constrain JSON responses to the actual schema. The existing
owned launcher keeps cloud features disabled, q8 KV cache, Flash Attention and one
model/worker. `OLLAMA_KEEP_ALIVE_SECONDS` defaults to 900 and
`OLLAMA_BATCH_SIZE` to 256, keeping the model available between stages and bounding
prefill batches. These are configuration controls, not measured speed guarantees.
Input plus output tokens must fit the configured hard context cap. Proxy/redirect
forwarding remains disabled; remote-backed models are rejected.

The local ledger and 200 SAR cloud experiment are independent. Paid calls remain
paused. A metadata check is not evidence that a generated project passed; review
actual run-linked calls, source hashes, Docker results and guides.

Relevant upstream references: [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs)
and [Ollama memory/model lifetime guidance](https://docs.ollama.com/faq).
