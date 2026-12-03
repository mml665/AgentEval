from agenteval.contracts import digest
from agenteval.presentation import model_usage, state_view, task_view


def test_task_is_recorded_or_explicitly_incomplete_not_guessed():
    case={'input':{'user_input':'分析岗位 {{fixture.job_id}}','fixture_id':'private-fixture','max_iterations':4}}
    missing=task_view(case,{})
    assert '{{' not in missing['text'] and missing['missing_parameters']
    actual=task_view(case,{'runtime':{'actual_task':'分析岗位 job-123'}})
    assert actual['text']=='分析岗位 job-123' and not actual['missing_parameters']
    assert 'fixture_id' not in actual['text']


def test_independent_state_missing_and_not_applicable_are_distinct():
    assert state_view(None,{'evaluators':[]})['status']=='not_applicable'
    profile={'evaluators':[{'id':'state_assertion'}]}
    assert state_view(None,profile)['status']=='missing'
    e={'status':'observed','source':'independent_environment_adapter','state':{'saved':['x']},'state_hash':'forged'}
    assert state_view(e,profile)['status']=='missing'
    e['state_hash']=digest(e['state'])
    assert state_view(e,profile)['status']=='obtained'


def test_judge_and_agent_usage_do_not_mix_and_unknown_is_not_zero():
    spans=[{'kind':'llm','name':'agent.chat','duration_ms':10,'attributes':{'gen_ai.usage.input_tokens':7,'gen_ai.usage.output_tokens':3}},
           {'kind':'llm','name':'llm.judge','duration_ms':20,'attributes':{},'events':[{'name':'judge.result','attributes':{'usage':{'prompt_tokens':100,'completion_tokens':10}}}]},
           {'kind':'llm','name':'agent.partial','duration_ms':30,'attributes':{'span.open':True}}]
    usage=model_usage(spans)
    assert usage['agent']['calls']==2 and usage['judge']['calls']==1
    assert usage['agent']['input_tokens']==7 and usage['judge']['input_tokens']==100
    assert usage['agent']['closed_duration_ms']==10 and usage['judge']['closed_duration_ms']==20
    assert usage['agent']['usage_samples']==1
    assert model_usage([spans[2]])['agent']['input_tokens'] is None
