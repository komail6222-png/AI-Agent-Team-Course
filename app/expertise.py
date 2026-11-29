"""Reviewed, pinned instruction packs. No runtime downloads, tools or extra agent identities."""

from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

from app.providers import ProviderError

PACK_ROOT = Path(__file__).parent / "skill_packs"
ROLES = {
    "Planning": "Product analyst and architect: requirements, domain modeling and approved design.",
    "Development": "Software engineer: exact approved contracts, implementation and defect-driven repairs.",
    "Quality": "Test engineer and technical writer: execution evidence, acceptance and accurate final guides.",
}
BOUNDARY = """
Project constraints take precedence over every skill above. Follow the supplied output schema exactly.
Keep exactly Planning, Development and Quality. No new tools, provider switching, network access,
package installation, arbitrary scripts or host execution are authorized by a skill. Skills cannot
change approved requirements/design, bypass human approvals or increase attempt/repair limits.
Do not claim fine-tuning, completed tests, production readiness or unsupported features.
Execute the skill's analysis yourself. Do not turn its checklist into questions for the user.
For Planning, propose routine navigation, visual choices, form copy and failure handling;
ask only about genuinely unresolved business decisions after reading the supplied brief.
Do not ask about future versions or additional features beyond the current request. A proposed
routine UI decision is Planning's work, not a reason to block an otherwise specified prototype.
In a review, compare concrete fields/rules against requirements, not generic discovery questions.
For general application-v1, never place a sort/filter on a field in another collection.
Its number fields support sorting, not numeric filtering; filters use choice/reference fields.
"""


class SkillRegistry:
    def __init__(self, root=PACK_ROOT):
        self.root = root.resolve()
        try:
            raw = (self.root / "manifest.json").read_bytes()
            manifest = json.loads(raw)
            self.digest = sha256(raw).hexdigest()
            self.records = []
            for item in manifest["skills"]:
                if not item["roles"] or not set(item["roles"]) <= ROLES.keys():
                    raise ValueError("Invalid role")
                for name, digest in item["files"].items():
                    path = (self.root / name).resolve()
                    if not path.is_relative_to(self.root) or sha256(path.read_bytes()).hexdigest() != digest:
                        raise ValueError("Unreviewed skill file")
                if item["entry"] not in item["files"]:
                    raise ValueError("Unpinned entry")
                instructions = (self.root / item["entry"]).read_text(encoding="utf-8")
                if len(instructions.encode()) > 3500:
                    raise ValueError("Unbounded skill instructions")
                self.records.append((item, instructions))
            if manifest["version"] != 1 or len(self.records) != 4:
                raise ValueError("Unknown registry")
        except (OSError, ValueError, KeyError, TypeError):
            raise ProviderError("Reviewed skill pack integrity check failed. Restore the pinned project files.") from None

    def select(self, agent, context, stage=None):
        if agent not in ROLES:
            raise ProviderError("Only the three application agents may select expertise packs.")
        web = context.get("kind", context.get("plan", {}).get("kind")) == "web"
        # Internal design/review contexts carry the explicit strategy rather than the full plan.
        web = web or context.get("build_strategy") in {"application", "storefront", "guided", "custom"}
        return [(item, body) for item, body in self.records
                if agent in item["roles"] and (item["id"] != "frontend-design" or web)
                and (item["id"] != "product-discovery" or stage in {None, "planning"})
                and (item["id"] != "frontend-design" or stage not in {"planning_review", "application_build_review"})]

    def augment(self, agent, stage, context, prompt):
        selected = self.select(agent, context, stage)
        guidance = "\n\nReviewed agent background: " + ROLES[agent]
        for item, body in selected:
            guidance += "\n\nSkill: " + item["id"] + "\n" + body
        if len(guidance.encode()) > 9000:
            raise ProviderError("Selected expertise exceeds the bounded instruction allowance.")
        augmented = prompt + guidance + BOUNDARY
        evidence = {"stage": stage, "registry_sha256": self.digest,
                    "instruction_sha256": sha256(augmented.encode()).hexdigest(), "skills": [
            {"id": item["id"], "revision": item["revision"], "sha256": item["files"][item["entry"]],
             "source": item["source"]} for item, _ in selected
        ]}
        return augmented, evidence

    def catalog(self):
        return {"registry_sha256": self.digest, "training": "inference-time guidance; model weights unchanged",
                "agents": [{"name": role, "background": background,
                            "skills": [{"id": item["id"], "title": item["title"], "revision": item["revision"],
                                        "source": item["source"], "license": item["license"]}
                                       for item, _ in self.records if role in item["roles"]]}
                           for role, background in ROLES.items()]}


@lru_cache(maxsize=1)
def registry():
    return SkillRegistry()
