from agenteval.contracts import EvaluatorSpec
from agenteval.evaluators import result
from agenteval.protection import redact, ViewPolicy, MARKER


def test_summary_describes_retrieval_condition_and_preserves_original():
    spec=EvaluatorSpec(id='rag',instance_id='recall',config={'metric':'recall','k':1})
    value=result(spec,'scored',0,{'metric':'recall','ranked':[],'relevance':{'document':1}},'Original reason retained')
    assert value['explanation']=='Original reason retained'
    assert '命中 0/1 个相关文档' in value['summary_zh'] and '低于阈值 1' in value['summary_zh']
    assert value['passed'] is False


def test_unknown_state_is_not_described_as_a_pass():
    spec=EvaluatorSpec(id='state_assertion',instance_id='saved')
    value=result(spec,'missing_evidence',evidence={'reason':'Independent environment snapshot unavailable'})
    assert '证据不足' in value['summary_zh'] and '不能确认业务成功' in value['summary_zh']
    assert value['passed'] is None and value['explanation']==''


def test_chinese_summary_follows_original_reason_field_protection():
    value={'result':{'explanation':'不应公开的完整理由','summary_zh':'不应公开的摘要'}}
    policy=ViewPolicy(paths=('/result/explanation',))
    hidden=redact(value,policy)
    assert hidden['result']['explanation']==hidden['result']['summary_zh']==MARKER
