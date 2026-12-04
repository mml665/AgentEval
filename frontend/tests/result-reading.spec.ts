import {test,expect,type Page,type APIRequestContext} from '@playwright/test';
const headers={Authorization:'Bearer local-browser-test-token-only'};
const answer=`## 诊断报告

本次回答包含 **关键事实** 与[公开资料](https://example.org/reference)。

| 条件 | 结果 |
| --- | --- |
| 独立保存 | 未完成 |

\`\`\`json
{"saved":false}
\`\`\`

<script>window.markdownExecuted=true</script>
<img src="https://example.org/pixel" onerror="window.markdownExecuted=true">

[不安全链接](javascript:alert(1))
![远程图片](https://example.org/remote.png)

${'### 执行细节\n\n长回答应跟随弹窗滚动，不创建内部滚动条。\n\n'.repeat(35)}`;
async function fixture(page:Page,request:APIRequestContext,reason='The answer claims success but the independent state shows no saved document.'){
 async function post(path:string,data:unknown){const r=await request.post('/api/v1/'+path,{headers,data});expect(r.ok(),await r.text()).toBeTruthy();return r.json();}
 const p=await post('projects',{name:'Acceptance development · researcher'});
 const a=await post('agents',{project_id:p.id,name:'researcher',adapter_type:'python'});
 const av=await post(`agents/${a.id}/versions`,{version:'development-candidate',configuration:{plugin_id:'example.order.v1'}});
 const b=await post('benchmarks',{project_id:p.id,name:'Business scenarios · human review pending'});
 const bv=await post(`benchmarks/${b.id}/versions`,{version:'1',cases:[{case_key:'one',input:{order_id:'1001'},assertions:{expected_output:{order_id:'1001',status:'shipped'}}}]});
 const pv=await post('profile-versions',{project_id:p.id,name:'Business development scores',version:'1',evaluators:[{instance_id:'answer',id:'exact_match'}]});
 const run=await post('evaluations',{agent_version_id:av.id,benchmark_version_id:bv.id,profile_version_id:pv.id});
 let currentReason=reason,passed=false;
 await page.route('**/api/v1/evaluations/*/story?*',async route=>{
  const response=await route.fetch(),data=await response.json();
  for(const row of data.items){row.business_name='长回答用例：'+ '核对事实、独立状态与写入证据'.repeat(4);row.actual_preview=answer.slice(0,160);row.actual={answer};row.checks=[{instance_id:'business_answer',passed,status:'scored',explanation:currentReason,required:true}];}
  await route.fulfill({response,json:data});
 });
 await page.goto(`/#/runs/${run.id}?project_id=${p.id}`);await page.getByLabel('访问令牌',{exact:true}).fill('local-browser-test-token-only');await page.getByRole('button',{name:'进入工作台'}).click();
 return {setReason:(value:string)=>{currentReason=value;},setPassed:(value:boolean)=>{passed=value;}};
}

test('summary distinguishes grading conclusions from plain answer previews and keeps badges inline',async({page,request})=>{
 const f=await fixture(page,request);
 const cell=page.locator('.finding-summary');await expect(cell).toContainText('评分结论');await expect(cell).toContainText('业务回答核验判定为未通过');await expect(cell).not.toContainText('诊断报告');
 const badges=await page.locator('.summary-badges .tag').evaluateAll(nodes=>nodes.map(n=>n.getBoundingClientRect().top));expect(badges[0]).toBe(badges[1]);
 expect((await page.locator('.case-summary-table').boundingBox())!.y).toBeLessThan(650);
 await expect(page.getByLabel('当前项目',{exact:true}).locator('option:checked')).toHaveText('公开资料研究 · 开发诊断');
 await expect(page.getByRole('heading',{name:'GPT Researcher 资料研究',exact:true})).toBeVisible();await expect(page.locator('.page-heading')).toContainText('开发候选版本');
 f.setPassed(true);f.setReason('The answer is supported by the reference.');await page.getByRole('button',{name:'刷新任务',exact:true}).click();await expect(cell).toContainText('已完成的评分项均通过');await expect(cell).not.toContainText('诊断报告');
 f.setReason('');await page.getByRole('button',{name:'刷新任务',exact:true}).click();await expect(cell).toContainText('回答预览');await expect(cell).not.toContainText('##');await expect(cell).not.toContainText('|');
});

test('answer safely renders Markdown and exposes original grading and answer text',async({page,request})=>{
 await fixture(page,request);let remoteImages=0;page.on('request',r=>{if(r.url().startsWith('https://example.org/'))remoteImages++;});
 await page.getByRole('button',{name:'查看用例详情',exact:true}).click();
 const modal=page.getByRole('dialog');await expect(modal).toContainText('具体评分理由为外文，请展开原文核对');
 await modal.getByText('评分理由原文、判断方法与技术标识',{exact:true}).click();await expect(modal.locator('.original-reason')).toContainText('The answer claims success');
 await modal.getByRole('button',{name:'阅读实际回答',exact:true}).click();
 await expect(modal.locator('.answer-markdown').getByRole('heading',{name:'诊断报告',exact:true})).toBeVisible();
 await expect(modal.locator('.answer-markdown table')).toContainText('独立保存');
 await expect(modal.locator('.answer-markdown pre')).toContainText('"saved":false');
 await expect(modal.locator('.answer-markdown script,.answer-markdown iframe,.answer-markdown img')).toHaveCount(0);
 expect(await page.evaluate(()=>Reflect.get(window,'markdownExecuted'))).toBeUndefined();expect(remoteImages).toBe(0);
 await expect(modal.locator('a[href^="javascript:"]')).toHaveCount(0);await expect(modal.getByRole('link',{name:'公开资料',exact:true})).toHaveAttribute('rel','noopener noreferrer');
 await modal.getByText('查看回答原文（Markdown）',{exact:true}).click();await expect(modal.locator('.answer-original pre')).toContainText('<script>window.markdownExecuted=true</script>');
 await page.screenshot({path:'../.build/result-reading-markdown.png'});
});

test('desktop and narrow details keep one vertical scroller and provide keyboard shortcuts to repair',async({page,request})=>{
 await fixture(page,request);await page.getByRole('button',{name:'查看用例详情',exact:true}).click();
 const modal=page.getByRole('dialog');await expect(modal.locator('.answer-markdown')).toBeVisible();
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:900});await modal.getByRole('button',{name:'阅读实际回答',exact:true}).click();
  const scroll=await modal.evaluate(dialog=>({rootOverflow:getComputedStyle(document.documentElement).overflow,
   inner:[...dialog.querySelectorAll('*')].filter(el=>{const s=getComputedStyle(el);return /(auto|scroll)/.test(s.overflowY)&&el.scrollHeight>el.clientHeight+2;}).map(el=>el.className),
   scrollable:dialog.scrollHeight>dialog.clientHeight+2}));
  expect(scroll.rootOverflow).toBe('hidden');expect(scroll.inner).toEqual([]);expect(scroll.scrollable).toBeTruthy();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBeTruthy();
  const backgroundY=await page.evaluate(()=>window.scrollY);await modal.hover();await page.mouse.wheel(0,500);expect(await page.evaluate(()=>window.scrollY)).toBe(backgroundY);
  await modal.getByRole('button',{name:'前往修复与复测',exact:true}).focus();await page.keyboard.press('Enter');
  await expect(page.getByRole('region',{name:'正式修复与复测'})).toBeInViewport();
  await modal.getByRole('button',{name:'查看判断清单',exact:true}).click();await expect(modal.getByRole('heading',{name:'判断清单',exact:true})).toBeInViewport();const heading=await modal.getByRole('heading',{name:'判断清单',exact:true}).boundingBox(),nav=await modal.getByRole('navigation',{name:'用例详情快捷操作'}).boundingBox();expect(heading!.y).toBeGreaterThanOrEqual(nav!.y+nav!.height-1);
  await page.screenshot({path:`../.build/result-reading-${width}.png`});
 }
 await page.keyboard.press('Escape');await expect(modal).toHaveCount(0);expect(await page.evaluate(()=>getComputedStyle(document.documentElement).overflow)).not.toBe('hidden');
});
