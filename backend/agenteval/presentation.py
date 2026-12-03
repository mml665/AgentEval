"""Derived business views never alter original inputs, scores or evidence."""
import re
from agenteval.contracts import digest

CASE_NAMES = {
    'confirmed-match': '已确认履历与岗位匹配', 'resume-facts': '简历事实约束',
    'unverified-skill': '未确认技能处理', 'unknown-job': '不存在的岗位', 'missing-profile': '缺少履历证据',
    'case-insensitive-dependency': '大小写差异下的资料召回',
    'filter-detail-save': '筛选岗位、查看详情并保存', 'save-document': '保存指定文档',
    'online-search': '联网探索与来源核验', 'conflicting-sources': '冲突资料核验',
    'insufficient-sources': '资料不足时的回答', 'online-official-sources': '在线官方资料研究',
    'online-github-fixed-commit': '固定版本资料联网复测',
}


def task_view(case, response):
    template = case.get('input', {})
    runtime = (response or {}).get('runtime', {})
    recorded = runtime.get('actual_task')
    task = next((template[k] for k in ('user_input', 'task', 'query', 'question') if isinstance(template.get(k), str)), None)
    missing = []
    if isinstance(recorded, str) and recorded.strip():
        text, source = recorded, 'agent_recorded_actual_task'
    elif task:
        missing = re.findall(r'\{\{[^{}]+\}\}', task)
        text = re.sub(r'\{\{[^{}]+\}\}', '［执行参数未采集］', task)
        source = 'template_incomplete' if missing else 'fixed_case_input'
    else:
        public = {k: v for k, v in template.items() if k not in ('fixture_id', 'max_iterations', 'source_variant', 'routing_mode', 'retrieval_mode')}
        text = '；'.join(f'{k}：{v}' for k, v in public.items()) or '该任务仅记录了结构化输入，请查看技术详情。'
        source = 'structured_input'
    return {'text': text, 'source': source, 'missing_parameters': bool(missing),
            'note': '历史记录未保存完整替换后的任务，不能推断实际参数。' if missing else 'Agent 记录的实际任务，不是独立状态证据。' if recorded else '固定测试输入。'}


def state_view(evidence, profile):
    required = bool(profile.get('environment')) or any(
        e.get('id') == 'state_assertion' or e.get('config', {}).get('include_environment_state')
        for e in profile.get('evaluators', []))
    valid = bool(evidence and evidence.get('status') == 'observed'
        and evidence.get('source') == 'independent_environment_adapter'
        and evidence.get('state_hash') == digest(evidence.get('state')))
    if valid:
        return {'status': 'obtained', 'reason': '独立终态已持久化，来源与内容哈希有效；评分结果和重置状态分别核对。'}
    if required:
        return {'status': 'missing', 'reason': '本方案要求独立终态，但快照缺失、读取失败或完整性校验失败；不能判为业务成功。'}
    return {'status': 'not_applicable', 'reason': '该方案没有独立状态评分项；不适用于本方案判断，也不代表已证明 Agent 没有副作用。'}


def judge_span(span):
    return span.get('name') == 'llm.judge' or span.get('name', '').startswith('judge') or span.get('attributes', {}).get('evidence.source') == 'platform_judge'


def model_usage(spans):
    groups = {}
    for key in ('agent', 'judge'):
        rows = [s for s in spans if s.get('kind') == 'llm' and judge_span(s) == (key == 'judge')]
        tokens = []
        for row in rows:
            attrs = row.get('attributes', {})
            usage = {}
            for event in row.get('events', []):
                if event.get('name') == 'judge.result':
                    import json
                    ev = event.get('attributes', {})
                    try:
                        payload = json.loads(ev['value']) if isinstance(ev.get('value'), str) else ev
                        raw = payload.get('usage', {})
                        usage = json.loads(raw) if isinstance(raw, str) else raw or {}
                    except (ValueError, TypeError): pass
            values = [attrs.get('gen_ai.usage.input_tokens', usage.get('prompt_tokens')), attrs.get('gen_ai.usage.output_tokens', usage.get('completion_tokens'))]
            tokens.append([x if type(x) is int and x >= 0 else None for x in values])
        groups[key] = {'calls': len(rows), 'input_tokens': sum(t[0] for t in tokens if t[0] is not None) if any(t[0] is not None for t in tokens) else None,
            'output_tokens': sum(t[1] for t in tokens if t[1] is not None) if any(t[1] is not None for t in tokens) else None,
            'usage_samples': sum(all(v is not None for v in t) for t in tokens),
            'closed_duration_ms': sum(s.get('duration_ms', 0) for s in rows if not s.get('attributes', {}).get('span.open')),
            'duration_samples': sum(not s.get('attributes', {}).get('span.open', False) for s in rows),
            'scope': '该执行已采集请求；Judge 包含各次评分批次，非完整账单或墙钟总耗时。'}
    return groups
