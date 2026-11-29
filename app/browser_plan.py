"""Typed, data-only browser acceptance for a single-field create-and-list workflow."""

from typing import Literal

from pydantic import Field, ValidationError

from app.schemas import FixedFeedback, StrictModel

PREFIX = 'Browser acceptance v1: '


def preserve_requested_check(design, idea):
    requested = [line.strip() for line in idea.splitlines() if line.strip().startswith(PREFIX)]
    if len(requested) != 1:
        return design
    lines = [line for line in design.splitlines() if not line.strip().startswith(PREFIX.strip())]
    return '\n'.join(lines).rstrip() + '\n\n' + requested[0]


class CreateListCheck(StrictModel):
    kind: Literal['create_list']
    route: str = Field(pattern=r'^/api/[a-z][a-z0-9_-]{0,31}$')
    field: str = Field(pattern=r'^[a-z][a-z0-9_]{0,31}$')
    sample: str = Field(min_length=1, max_length=80)
    blank_message: str = Field(min_length=1, max_length=100)
    save_requirement: str = Field(pattern=r'^REQ-\d{2}$')
    reject_requirement: str = Field(pattern=r'^REQ-\d{2}$')
    list_items: Literal['input_text'] | None = None


def create_list_routes(design, endpoints, browser_requirement_ids):
    lines = [line.strip() for line in design.splitlines() if line.strip().startswith(PREFIX.strip())]
    if not lines:
        return None
    try:
        if len(lines) != 1 or not lines[0].startswith(PREFIX):
            raise ValueError
        check = CreateListCheck.model_validate_json(lines[0].removeprefix(PREFIX))
    except (ValueError, ValidationError):
        raise FixedFeedback('Provide one Browser acceptance v1 line with valid create_list JSON') from None
    endpoint = next((e for e in endpoints if e.method == 'POST' and e.path == check.route), None)
    if not endpoint or len(endpoint.request) != 1:
        raise FixedFeedback('Browser create_list route must be an approved POST with one required string field')
    field = endpoint.request[0]
    if field.name != check.field or field.type != 'string' or not field.required or field.nullable:
        raise FixedFeedback('Browser create_list field must match the required string in the approved POST')
    if (not {check.save_requirement, check.reject_requirement} <= set(browser_requirement_ids)
            or not check.sample.strip() or not check.blank_message.strip()):
        raise FixedFeedback('Browser create_list needs browser requirement IDs and nonblank sample and message')
    if len(endpoints) != 2 or not any(
        e.method == 'GET' and not e.request and len(e.response) == 1 and e.response[0].type == 'array'
        for e in endpoints
    ):
        raise FixedFeedback('Declare both routes for Browser create_list: its approved POST and a parameterless GET that returns the list in one array field')
    return check


def create_list_check(design, api):
    check = create_list_routes(design, api.endpoints, api.browser_requirement_ids)
    if check is None:
        return None
    statuses = {case.status for case in api.cases if case.method == 'POST' and case.path == check.route
                and case.status < 300}
    if len(statuses) != 1:
        raise FixedFeedback('Browser create_list needs one unambiguous successful POST status in approved cases')
    from app.frontend_runtime import list_refresh
    if not list_refresh(api):
        raise FixedFeedback('Browser create_list needs a parameterless GET with one array field and ordered GET, successful POST, changed GET examples')
    if check.list_items == 'input_text':
        list_field = next(endpoint.response[0].name for endpoint in api.endpoints if endpoint.method == 'GET')
        saved = []
        for case in api.cases:
            if case.status >= 300:
                continue
            if case.method == 'POST':
                saved.append(case.values[check.field])
            elif case.expected.get(list_field) != saved:
                raise FixedFeedback('Browser create_list input_text requires approved GET examples to match saved input strings in order')
    return check, next(iter(statuses))
