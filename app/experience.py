"""Idea-specific, typed interaction design; no model-supplied scripts, CSS or links."""

from typing import Literal

from pydantic import Field, model_validator

from app.schemas import StrictModel


class ExperienceSection(StrictModel):
    heading: str = Field(min_length=3, max_length=80)
    body: str = Field(min_length=15, max_length=300)


class EntityExperience(StrictModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,29}$")
    singular: str = Field(min_length=2, max_length=60)
    create_label: str = Field(min_length=3, max_length=60)
    empty_title: str = Field(min_length=5, max_length=100)
    empty_body: str = Field(min_length=15, max_length=240)


class Experience(StrictModel):
    version: Literal["experience-v1"] = "experience-v1"
    mode: Literal["workspace", "portal", "catalogue"]
    audience: str = Field(min_length=5, max_length=160)
    primary_goal: str = Field(min_length=10, max_length=240)
    home_label: str = Field(min_length=2, max_length=40)
    primary_entity: str = Field(pattern=r"^[a-z][a-z0-9_]{0,29}$")
    primary_action: Literal["browse", "create"] = "browse"
    primary_label: str = Field(min_length=3, max_length=60)
    show_counts: bool = False
    sections: list[ExperienceSection] = Field(default_factory=list, max_length=3)
    entities: list[EntityExperience] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def unique_entities(self):
        if len({entity.key for entity in self.entities}) != len(self.entities):
            raise ValueError("Experience entity labels must be unique")
        return self


EXPERIENCE_PROMPT = """
Design experience-v1 around this idea's audience and primary job, not around a demo domain.
Use workspace mode for internal operations, portal for a welcoming service/community entry,
or catalogue for browsing a collection. All modes share the approved real data operations.
Supply audience, primary_goal, home_label, primary_entity and a meaningful primary_label.
primary_action is browse or create for an existing collection; no fictional action or URL.
Include one entity-copy entry for EVERY collection: key, singular, create_label,
empty_title and empty_body in this idea's vocabulary. Avoid generic 'record' labels.
Choose up to three useful informational sections relevant to the brief. Plain text only;
do not invent reviews, customers, statistics, functionality or business claims.
Counts are optional; show_counts=true only when counts help this particular workflow.
Planning chooses navigation, copy and layout; the user need not specify database fields
or framework names. Expose actual material business ambiguities and unsupported requests.
Experience choices remain subject to human requirements/design approval.
"""
