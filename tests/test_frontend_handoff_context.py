"""Frontend receives one typed API plus its actual UI, without changing approved artifacts."""
from copy import deepcopy
import json

import pytest

from app.custom_api import MARKER, embed
from app.custom_v2 import generate_piece
from app.custom_web import FILE_HINTS, validate_piece
from app.frontend_bindings import binding_contract
from app.providers import ProviderError
from app.schemas import SourceFile
from test_custom_api import api, proposed
from test_custom_web import SOURCES


def test_frontend_handoff_preserves_prose_requirements_and_exact_api_without_backend_source():
    plan=embed(proposed()).model_dump()
    context={'plan':plan,'repair_attempt':0}
    original=deepcopy(context)
    files=[SourceFile(path='domain.py',content=SOURCES['domain.py'])]
    captured=[]
    def call(agent,stage,schema,task,prompt):
        captured.append(task)
        return schema.model_validate({'path':task['target_file'],'content':SOURCES[task['target_file']]})
    for path in ('static/index.html','static/style.css','static/app.js'):
        generate_piece(call,context,files,path,api())
    assert context==original
    for task in captured:
        assert task['plan']['requirements']==plan['requirements']
        assert task['plan']['design']==plan['design'].split(MARKER)[0]
        assert task['api_contract']==api().model_dump()
        assert all(file['path'].startswith('static/') for file in task['generated_files'])
        assert SOURCES['domain.py'] not in json.dumps(task)
    assert [file['path'] for file in captured[-1]['generated_files']]==['static/index.html','static/style.css']
    assert captured[-1]['frontend_engineering']['dom_ids']


def test_reviewed_html_draft_with_idless_submit_does_not_need_a_correction_call():
    context = {'plan': embed(proposed()).model_dump(), 'custom_planning': 'constrained'}
    original = deepcopy(context)
    draft = SOURCES['static/index.html'].replace('id="amount"', 'id="amount" name="amount"').replace(
        'id="factor"', 'id="factor" name="factor"').replace('</form>', '</form><p id="status" role="status"></p>')
    files = [SourceFile(path='domain.py', content=SOURCES['domain.py'])]

    def call(agent, stage, schema, task, prompt):
        assert (agent, stage) == ('Development', 'custom_source')
        return schema.model_validate({'path': task['target_file'], 'content': draft})

    generate_piece(call, context, files, 'static/index.html', api())
    assert context == original
    assert files[0].content == SOURCES['domain.py']
    assert files[1].content == draft.replace('<button>', '<button id="agent-submit-0">')
    assert binding_contract(files[1].content, api())['actions'][0]['button'] == 'agent-submit-0'


def test_frontend_repair_keeps_only_target_previous_file_and_unmodified_quality_evidence():
    current=[{'path':path,'content':content} for path,content in SOURCES.items()]
    current.append({'path':'tests/test_app.py','content':'INDEPENDENT TEST BYTES'})
    context={'plan':embed(proposed()).model_dump(),'repair_attempt':1,'quality':{'findings':['Keep input after failure']},'current_files':current}
    original=deepcopy(context)
    files=[SourceFile(path='domain.py',content=SOURCES['domain.py']),SourceFile(path='static/index.html',content=SOURCES['static/index.html'])]
    tasks=[]
    def call(agent,stage,schema,task,prompt):
        tasks.append(task)
        content='body{background:url(static/icon.svg)}' if stage=='custom_source' else SOURCES['static/style.css']
        return schema.model_validate({'path':'static/style.css','content':content})
    generate_piece(call,context,files,'static/style.css',api())
    assert context['current_files']==original['current_files']
    assert context['plan']==original['plan']
    assert tasks[0]['previous_file']==next(file for file in current if file['path']=='static/style.css')
    assert tasks[1]['previous_file']['content']=='body{background:url(static/icon.svg)}'
    assert all(task['quality']==original['quality'] for task in tasks)
    assert all('INDEPENDENT TEST BYTES' not in json.dumps(task) for task in tasks)


def test_backend_context_and_previous_domain_source_are_unchanged():
    context={'plan':embed(proposed()).model_dump(),'repair_attempt':1,'current_files':[{'path':'domain.py','content':SOURCES['domain.py']}]}
    original=deepcopy(context)
    def call(agent,stage,schema,task,prompt):
        assert task['plan']==original['plan'] and MARKER in task['plan']['design']
        assert task['previous_file']==original['current_files'][0]
        return schema.model_validate({'path':'domain.py','content':SOURCES['domain.py']})
    generate_piece(call,context,[],'domain.py',api())
    assert context==original


def test_frontend_capability_hints_match_policy_without_relaxing_it():
    assert 'No url() anywhere' in FILE_HINTS['static/style.css']
    assert 'charset and viewport only' in FILE_HINTS['static/index.html']
    validate_piece('static/style.css','body{background:linear-gradient(#fff,#eee);font-family:system-ui}button:focus-visible{outline:2px solid blue}')
    validate_piece('static/index.html','<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><link rel="stylesheet" href="static/style.css"><script src="static/app.js" defer></script></head><body><main>App</main></body></html>')
    with pytest.raises(ProviderError,match='without imports, URLs'):
        validate_piece('static/style.css','body{background:url(static/icon.svg)}')
    with pytest.raises(ProviderError,match='Unsupported HTML'):
        validate_piece('static/index.html','<head><meta name="theme-color" content="#fff"></head>static/style.css static/app.js')
