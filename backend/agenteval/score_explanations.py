"""Chinese presentation summaries; never replace the original reason or alter a grade."""
import re


def chinese_summary(spec, status, score, evidence, original):
    try:
        if status != 'scored':
            label = '需要人工复核' if status == 'pending_review' else '评分执行异常' if status == 'evaluator_error' else '证据不足'
            if re.search(r'[\u3400-\u9fff]', original): return label + '：' + brief(original)
            reason = (evidence or {}).get('reason', '')
            if 'snapshot' in reason.lower() or 'environment state' in original.lower(): return label + '：未取得完整且校验有效的独立环境状态，不能确认业务成功。'
            if 'budget' in original.lower(): return label + '：裁判调用或金额预算不足，本项没有形成有效业务判断。'
            return label + '：该项所需输入、观测或有效评分未齐备；具体缺口见原始理由与证据。'
        if re.search(r'[\u3400-\u9fff]', original): return brief(original)
        passed = score >= spec.threshold
        outcome = '达到' if passed else '低于'
        threshold = f'评分 {score:.3g}，{outcome}阈值 {spec.threshold:.3g}。'
        if spec.id == 'exact_match': return '实际输出与固定参考值' + ('一致。' if passed else '不一致。') + threshold
        if spec.id == 'rag':
            relevant = {k for k,v in evidence.get('relevance', {}).items() if v > 0}
            hits = len(set(evidence.get('ranked', [])) & relevant)
            metric = {'recall':'召回率','hit':'相关资料命中','mrr':'首条相关资料排名','ndcg':'检索排序质量'}.get(evidence.get('metric'), '检索质量')
            return f'前 {spec.config.get("k",5)} 位返回 {len(evidence.get("ranked",[]))} 项，命中 {hits}/{len(relevant)} 个相关文档；{metric}{threshold}'
        if spec.id == 'state_assertion':
            checks = evidence.get('checks', [])
            bad = [c for c in checks if c.get('passed') is False]
            return f'独立状态的 {len(checks)} 项固定条件中，{len(bad)} 项不满足' + ('（包括要求的字段缺失）。' if any(c.get('present') is False for c in bad) else '。') + threshold
        if spec.id == 'json_schema': return f'输出结构存在 {len(evidence.get("errors",[]))} 项已记录校验错误。' + threshold
        if spec.id == 'tool_call':
            counts=evidence.get('counts',{})
            return f'逐调用条件：{counts.get("passed",0)} 项通过，{counts.get("failed",0)} 项失败，{counts.get("unknown",0)} 项未知；核对参数、顺序、结果与使用记录。' + threshold
        if spec.id == 'tool_selection': return f'缺少 {len(evidence.get("missing",[]))} 个必需工具，存在 {len(evidence.get("disallowed",[]))} 个未允许工具；禁止调用 {len(evidence.get("forbidden_calls",[]))} 次。' + threshold
        if spec.id == 'tool_arguments': return '逐工具核对必填字段及固定参数值，得分按符合条件的工具比例计算。' + threshold
        if spec.id == 'trajectory':
            values=list(evidence.get('checks',{}).values())
            return f'执行轨迹的固定步骤、顺序和约束中，{sum(v is False for v in values)} 项失败，{sum(v is None for v in values)} 项未知。' + threshold
        return '裁判已按固定业务条件给出' + ('通过' if passed else '未通过') + '判定；具体条件以原始理由为准。' + threshold
    except (TypeError, ValueError, AttributeError):
        return '中文摘要暂不可用，请核对原始理由；原始评分保持不变。'


def brief(text):
    text=' '.join(text.split())
    if len(text)<=180:return text
    sentence=re.split(r'(?<=[。！？])',text)[0]
    return sentence if len(sentence)<=180 else text[:160]+'…（完整理由见原文）'
