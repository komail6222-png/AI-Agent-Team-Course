# Requirement-to-implementation mapping

New general-application Planning designs include `traces`: exactly one entry for every
requirement ID, with one to four capability targets. Each collection target identifies
the actual entity and machine field names. This is a typed handoff between the existing
Planning, Development and Quality roles, not another agent.

```json
{"requirement_id":"REQ-03","targets":[{"capability":"filter","entity":"tasks","fields":["status"]}]}
```

The validator checks the full map against the contract before it can be approved or
compiled. Unknown collections/fields, duplicate or omitted requirement IDs, filtering
text/numeric fields, relationships on non-reference fields and uniqueness mappings that
do not match `unique_together` are rejected. Reported unsupported requirements need
explicit unsupported targets and continue to block compilation.

| Target | Required mapping |
|---|---|
| Home, preview, download, tests, guides, scope | Platform target; no entity or fields |
| CRUD, search, CSV, persistence, layout | Actual collection; optional fields must belong to it |
| Filter | Explicit choice/reference fields in the selected collection |
| Sort, validation | Explicit fields in the selected collection |
| Relationships | Reference fields on the dependent collection |
| Uniqueness | Exact configured field combination; field order is immaterial |

The design view shows a desktop table and mobile expandable cards. Requirement prose,
IDs, page names and fields retain their source text during Arabic/English switching.
The model's mapping remains reviewable: structurally valid targets do not prove that
the model understood the requirement correctly or that every behavior was tested.

## Delivery and verification

The compiler adds `REQUIREMENT_TRACEABILITY.json` only when the approved contract has a
map. It records implementation and **verification targets**, not test results:

- Backend behavior points to `app.py` and `tests/test_app.py`.
- Search/filter/sort/layout/home behavior points to reviewed frontend assets and a
  required browser journey. Backend acceptance results alone are not browser evidence.
- Controller-owned preview/download/guides/testing boundaries point to controller
  verification rather than fabricated generated files.

Quality still requires executed, passing Docker checks before preparing final guides.
The developer guide includes the approved mapping; the ZIP contains the map, exact
source, approved plan and actual Quality/agent evidence. Changes to an approved map
invalidate source equality and require a new reviewed design/version and approvals.

Legacy designs without a map keep their exact source/serialization and have no invented
mapping. A deliberate contract revision can add one without inference. The contract
editor also accepts an architecture explanation so incorrect storage/framework prose
can be corrected with the typed design. It cannot embed another contract, alter history
or reuse old approvals. No generated source is executed by the editor.

## Bounded correction

When a model response fails a trace validator, only fixed project-authored validation
messages may enter `validation_feedback` for the existing bounded provider retry. Raw
responses, field values and unrelated validation errors are never copied into that
feedback. Every attempt retains usage/outcome evidence; feedback is checked against
the input-byte limit before another reservation. Existing retries, timeouts, local/cloud
ledgers and the two-code-repair limit remain unchanged. This retry path was verified
with explicit provider doubles; the PantryPal live sample needed no schema retry.

Reproduce:

```powershell
uv run python -m scripts.checks --mysql --docker
uv run python -m scripts.ui_traceability_smoke --project TRACED_PROJECT_ID
uv run python -m scripts.ui_idea_delivery_smoke --project COMPLETED_PROJECT_ID
```
