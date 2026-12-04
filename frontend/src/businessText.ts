/** Display aliases only: immutable resource identities and original evidence stay intact. */
const labels:Record<string,string>={
  career:'Career 岗位与履历',researcher:'GPT Researcher 资料研究',browser:'Browser Use 浏览器操作',
  'Career diagnostic (not business acceptance)':'Career 组件诊断（非业务验收）',
  'Business scenarios · human review pending':'业务场景（待独立人工复核）',
  'Independent observer fault diagnostic':'独立状态观测故障诊断',
  'Online fixed-commit source transport compatibility':'固定版本在线资料兼容性核验',
  'Business development scores':'业务质量判断（开发诊断）',
  'component-normalization':'检索大小写归一化',
  'independent-hybrid-component':'独立混合检索组件',
  'public-document-qa-hybrid':'公开文档检索问答',
  'workflow-protocol':'工作流协议检查',
  'development-candidate':'开发候选版本',
  'keyword-baseline':'关键词筛选基线',
  'casefold-1':'大小写归一化修复版',
  'pilot-1':'首次诊断基线',
};
export function businessLabel(value:string){
  if(labels[value])return labels[value];
  const project=value.match(/^Acceptance development\s*.*?\b(career|researcher|browser)\b(.*)$/i);
  if(project)return `${{career:'Career 岗位与履历',researcher:'公开资料研究',browser:'浏览器业务操作'}[project[1].toLowerCase()]} · 开发诊断${project[2]}`;
  if(value.startsWith('development-'))return `开发诊断版本 · ${value.slice(12)}`;
  if(value.startsWith('keyword-'))return `关键词筛选基线 · ${value.slice(8)}`;
  if(/^regression-[a-f0-9]{8}$/.test(value))return `回归用例版本 · ${value.slice(11)}`;
  return value;
}

export interface BusinessCheck {instance_id:string;passed:boolean|null;status:string;explanation:string;summary_zh?:string|null;required:boolean}
export const ruleNames:Record<string,string>={business_answer:'业务回答核验',research_facts:'关键事实',citation_support:'引用支持',saved_state:'独立保存与写入',recall:'相关资料召回',answer:'回答正确性'};
export function plainPreview(text:string){
  return text.replace(/```[\s\S]*?(?:```|$)/g,' ［代码片段］ ').replace(/<[^>]*>/g,' ')
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g,'$1').replace(/^[ \t]*#{1,6}\s*/gm,'')
    .replace(/^\s*\|?[\s:|-]*---[\s:|-]*\|?\s*$/gm,' ').replace(/[|*`~>]/g,' ').replace(/^\s*[-:=]{3,}\s*$/gm,' ').replace(/\s+/g,' ').trim();
}
const reasons:Record<string,string>={
  'Required observable input is absent':'缺少该规则要求的可观测输入。',
  'Observation channel is incomplete':'所需观测通道不完整，无法作出可靠判断。',
  'Agent execution did not produce a gradable result':'执行没有产生可评分结果。',
  'Evaluator could not process supplied evidence':'评分器无法处理当前证据。',
  'Judge subject or reference is absent':'缺少待评审内容或参考依据。',
};
export function checkSummary(check:BusinessCheck){
  if(check.summary_zh?.trim())return plainPreview(check.summary_zh);
  const raw=check.explanation.trim();
  if(reasons[raw])return reasons[raw];
  if((raw.match(/[\u3400-\u9fff]/g)||[]).length>raw.length*.15)return plainPreview(raw);
  const name=ruleNames[check.instance_id]||'该项业务规则';
  const status=check.passed===true?'通过':check.passed===false?'未通过':'证据不足';
  let detail='';
  if(check.passed===false&&/^The answer claims .*but the independent (?:environment )?state/i.test(raw))detail='回答声称的结果与独立状态不一致。';
  else if(check.passed===false&&/^The answer (?:failed to retrieve any source material|provides no (?:substantive content|explanation)|states it could not gather any source material)/i.test(raw))detail='回答缺少要求的事实内容或资料依据。';
  else if(check.passed===true&&/^All required factual conclusions are supported by/i.test(raw))detail='评分器认为必要事实有引用资料支持。';
  else if(check.passed===true&&/^The answer correctly identifies the (?:constructed )?conflicting source/i.test(raw))detail='评分器认为回答识别了冲突来源。';
  else if(check.passed===true&&/^The answer correctly (?:identifies|acknowledges) the evidence gap/i.test(raw))detail='评分器认为回答正确指出了证据缺口。';
  return `${name}判定为${status}。${detail}${raw?'具体评分理由为外文，请展开原文核对。':'评分器未提供文字理由。'}`;
}
export function finding(checks:BusinessCheck[],preview:string){
  const failed=checks.filter(c=>c.passed===false),unknown=checks.filter(c=>c.passed==null);
  const priority=failed.length?failed:unknown.length?unknown:checks;
  const reason=priority.find(c=>c.summary_zh?.trim()||c.explanation.trim());
  if(!reason)return {label:'回答预览',text:plainPreview(preview).slice(0,140)||'尚无回答；当前评分项未提供可用文字理由。'};
  const counts=failed.length||unknown.length?`未通过 ${failed.length} 项，证据不足 ${unknown.length} 项。`:'已完成的评分项均通过。';
  return {label:'评分结论',text:(counts+checkSummary(reason)).slice(0,180)};
}

export function versionLabel(value:string){const label=businessLabel(value);return label===value?`v${value}`:label;}
