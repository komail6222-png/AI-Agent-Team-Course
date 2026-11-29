from pydantic import Field, ValidationError, create_model

from app.custom_web import file_schema
from app.providers import source_validation_feedback
from test_custom_api import create


def schema():
    return create_model('CompactSourceFixture',__base__=file_schema('static/app.js'),
                        content=(str,Field(min_length=20,max_length=42)))


def test_budget_feedback_uses_only_trusted_limit_never_rejected_input():
    model=schema()
    try:
        model.model_validate({'path':'static/app.js','content':'UNTRUSTED_PRIVATE_TEXT'*10})
    except ValidationError as error:
        findings=source_validation_feedback(error,model)
    assert len(findings)==1 and '42-character' in findings[0]
    assert 'UNTRUSTED' not in findings[0]


def test_oversized_source_gets_fixed_feedback_within_existing_provider_retry_bound(service):
    project=create(service)
    class Fixture:
        name='ollama'
        model='deterministic-offline-fixture'
        calls=0
        def complete(self,stage,model,context,prompt):
            self.calls+=1
            if self.calls==1:
                return {'path':'static/app.js','content':'REJECTED_SOURCE_VALUE'*10},0
            assert '42-character' in context['validation_feedback'][0]
            assert 'REJECTED_SOURCE_VALUE' not in str(context)
            return {'path':'static/app.js','content':'// complete compact fixture\n'},0
    fixture=service.provider=Fixture()
    result=service._call(project)('Development','custom_source',schema(),{'target_file':'static/app.js'},'Fixture')
    assert result.content=='// complete compact fixture\n' and fixture.calls==2
    assert service.snapshot(project)['repairs']==0
