import json

import httpx
import pytest

from app.config import Settings
from app.providers import OllamaProvider
from app.schemas import Plan
from test_custom_web import PLAN


@pytest.mark.parametrize('model',['qwen3:8b','qwen3.5:9b'])
@pytest.mark.parametrize('stage,enabled',[('planning',True),('planning_review',True),('custom_quality_review',True),
                                          ('custom_backend_cases',True),('custom_backend_cases_correction',True),
                                          ('custom_backend_cases_recheck',True),('custom_backend_expected',True),
                                          ('documentation',False),('custom_source',False),('custom_backend_tests',False)])
def test_reasoning_is_explicit_bounded_stage_specific_and_never_returned(monkeypatch,model,stage,enabled):
    sent=[]
    def respond(request):
        if request.url.path=='/api/show':
            return httpx.Response(200,json={'capabilities':['thinking','completion'],'thinking':{'values':[False,True]}})
        sent.append(json.loads(request.content))
        return httpx.Response(200,json={'done':True,'message':{'content':json.dumps(PLAN),'thinking':'PRIVATE INTERNAL TRACE'},
                                      'prompt_eval_count':100,'eval_count':200})
    real=httpx.Client
    monkeypatch.setattr('app.providers.httpx.Client',lambda **kw:real(transport=httpx.MockTransport(respond),**kw))
    settings=Settings(_env_file=None,ollama_model=model,ollama_reasoning=True,ollama_cpu_threads=14)
    value,tokens=OllamaProvider(settings).complete(stage,Plan,{'idea':'Small scaling tool'},'Planning')
    assert 'PRIVATE INTERNAL TRACE' not in value and tokens==300
    assert sent[0]['think'] is enabled
    assert sent[0]['options']['num_predict']==(8192 if enabled else 2000)
    assert sent[0]['options']['num_thread']==14
    assert sent[0]['options']['num_ctx']<=settings.ollama_context_tokens
