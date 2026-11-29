# Third-party instruction material

## Anthropic frontend-design

Source: https://github.com/anthropics/skills/tree/41bbe19d1a1a7eaab5e7bb9050a417e5c6cffc8f/skills/frontend-design

Revision: `41bbe19d1a1a7eaab5e7bb9050a417e5c6cffc8f` (3 September 2026).
License: Apache License 2.0, retained in `app/skill_packs/frontend-design/LICENSE.txt`.
The upstream `SKILL.md` is retained as reference material. Line endings/final newline
may be normalized by Git. `ADAPTER.md` is a project-specific adaptation for the
approved runtime, offline assets, approval gates and prototype scope; it is the
bounded instruction entry used by the application. It does not copy the upstream's
hypothetical client history into a user's brief. Manifest SHA-256 hashes pin all
bundled files. No upstream scripts are installed or executed.

The other three packs are project-authored. Their `SKILL.md` frontmatter follows the
open Agent Skills directory convention: https://agentskills.io/specification.
This integration loads instruction text during inference; it does not fine-tune a
model, grant tool permissions, perform runtime internet retrieval or install a
Codex/VS Code extension. The agents remain Planning, Development and Quality.
