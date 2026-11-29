"""Development handoff for the reviewed runtime; no inference or generated-code execution."""

GUIDANCE = '''
The backend_engineering brief describes runtime constraints, not new business requirements.
For a stateless API, leave the state dictionary untouched and return only the approved response fields.
Question navigation, progress and restart belong in the browser when the plan assigns them there.
For each method/path, read values only with the literal names under that route's request_keys.
Do not use visible labels, response keys, state keys or alternate spellings as input keys.
If request_keys is empty, do not read any key from values for that route.
Start by checking every initial_read_example against a completely empty state dictionary.
Required nullable fields must be present with None, not omitted; use an explicit response mapping.
Compute and validate a complete result before mutating state. A rejected input must not change saved data.
Both the response AND state must contain only JSON primitives: dict/list/str/int/finite float/bool/None.
datetime.date/datetime, Decimal, Fraction, sets and tuples are not approved JSON field types.
Convert dates to ISO strings with .isoformat(), and use the approved numeric response type, before state.update.
If the approved contract calls for rounded monetary results, round each final response value to the approved
precision before returning it. Formatting the browser display alone leaves binary float artifacts in the API.
During repair, inspect the exact actual and expected numbers before changing validation or route dispatch.
For a stateful conflict, replay the earlier successful writes in the ordered examples before the rejected request.
Compare records using only the uniqueness fields stated in the requirements. If a time slot alone is unique,
changing the submitter does not make it available. Check for conflicts before writing and preserve the original record.
Do not add a uniqueness rule just because input text repeats. For repeated_successful_writes, replay the approved
sequence and honor the successful status on the repeated request. If the plan says to append both entries, keep both.
When the approved examples do not require an exact error body, return a short user-facing error string under the
error key for domain rejections. Match the approved interface language and explain the corrective action.
Do not serialize the whole response to a string; the envelope performs JSON serialization.
If the approved format is strict, validate its exact representation: Python date parsers may accept compact
or non-zero-padded forms. For a date-only ISO field, datetime.datetime.strptime(text,'%Y-%m-%d').date().isoformat()
must equal the original input. A datetime object's isoformat() includes a time (T00:00:00), so comparing it directly
to YYYY-MM-DD incorrectly rejects every valid date. Use a date object or date-only strftime for that comparison.
Mentally walk through the approved sequence: empty GET, valid POST, restored GET, rejected POST, preserved GET.
These are implementation checks; preserve the actual approved endpoints, fields, formulas and statuses.
'''


def brief(api):
    """Surface approved examples without inferring defaults or expected results."""
    initial=[]
    for case in api.cases:
        if case.method!='GET':
            break
        if case.status<300:
            initial.append({'path':case.path,'values':dict(case.values),'status':case.status,
                            'expected':case.model_dump()['expected']})
    seen = set()
    repeated = []
    for index, case in enumerate(api.cases, 1):
        if case.method != 'POST' or case.status >= 300:
            continue
        identity = (case.path, tuple(sorted(case.values.items())))
        if identity in seen:
            repeated.append({'case': index, 'path': case.path, 'values': dict(case.values), 'status': case.status})
        seen.add(identity)
    return {'runtime':'reviewed-wsgi-json-v1','form_values':'strings',
            'routes':[{'method':endpoint.method,'path':endpoint.path,
                       'request_keys':[field.name for field in endpoint.request]}
                      for endpoint in api.endpoints],
            'initial_state':{},'persistence':'original mutable state, successful POST only',
            'initial_read_examples':initial,
            'repeated_successful_writes':repeated,
            'response_rules':['Return (status, dictionary), not serialized JSON.',
                              'Required nullable fields are present with None before a result exists.',
                              'Only declared JSON field types in responses and persisted state.',
                              'Finish validation before updating the original state dictionary.']}
