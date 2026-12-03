import { test, expect } from '@playwright/test';

const token='local-browser-test-token-only';
test('home discovers three Agents, explains sources and evidence, and requires informed retest confirmation',async({page,request})=>{
  const headers={Authorization:`Bearer ${token}`};
  async function post(path:string,data:unknown){const r=await request.post(`/api/v1/${path}`,{headers,data});expect(r.ok(),await r.text()).toBeTruthy();return r.json();}
  const original=await (await request.get('/api/v1/operations/workspace-config',{headers})).json();
  const entries=[];
  for(const [id,name,purpose] of [['career','Career','岗位匹配与履历事实检查'],['researcher','GPT Researcher','资料研究与引用核验'],['browser','Browser Use','网页筛选、详情和保存']]){
    const p=await post('projects',{name:`Discovery ${id}`});
    const a=await post('agents',{project_id:p.id,name,adapter_type:'python'});
    const av=await post(`agents/${a.id}/versions`,{version:'1',configuration:{plugin_id:'example.order.v1'}});
    const b=await post('benchmarks',{project_id:p.id,name:'构造订单流程'});
    const bv=await post(`benchmarks/${b.id}/versions`,{version:'1',cases:[{case_key:'find-order',input:{order_id:'1001'},assertions:{expected_output:{order_id:'1001',status:'shipped'}}}]});
    const pv=await post('profile-versions',{project_id:p.id,name:'固定正确性方案',version:'1',evaluators:[{instance_id:'answer',id:'exact_match'}]});
    await post('evaluations',{agent_version_id:av.id,benchmark_version_id:bv.id,profile_version_id:pv.id});
    entries.push({id,name,purpose,project_id:p.id,agent_version_id:av.id,benchmark_version_id:bv.id,profile_version_id:pv.id,source:{kinds:['constructed'],details:'自动页面测试使用构造订单，不是这三个外部 SDK 的业务验收。',urls:[]},impact:'离线订单插件，无外部写入；本次仅验证产品操作流程。'});
  }
  const save=await request.put('/api/v1/operations/workspace-config',{headers,data:{revision:original.revision,configuration:{environment:'acceptance',label:'验收环境',switches:[{label:'日常环境',url:'http://localhost:8010/#/connected-agents'}],agents:entries}}});expect(save.ok(),await save.text()).toBeTruthy();
  for(const e of entries) await post('evaluations',{agent_version_id:e.agent_version_id,benchmark_version_id:e.benchmark_version_id,profile_version_id:e.profile_version_id});
  try{
    await page.goto('/');await page.getByLabel('访问令牌',{exact:true}).fill(token);await page.getByRole('button',{name:'进入工作台'}).click();
    await expect(page.getByRole('complementary',{name:'当前环境'})).toContainText('验收环境');
    await page.getByRole('navigation',{name:'主导航'}).getByRole('link',{name:'已接入 Agent',exact:true}).click();
    for(const name of ['Career','GPT Researcher','Browser Use'])await expect(page.getByRole('heading',{name,exact:true})).toBeVisible();
    // Directory actions must stay inside their own card and receive the click,
    // including narrow desktop columns, mobile layouts and both color themes.
    for(const theme of ['light','dark']){
      await page.setViewportSize({width:1440,height:1000});
      await page.getByLabel('主题',{exact:true}).selectOption(theme);
      for(const width of [1585,1280,1024,768,390]){
        await page.setViewportSize({width,height:1000});
        expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBeTruthy();
        for(const button of await page.locator('.agent-actions > *').all()){
          await button.scrollIntoViewIfNeeded();
          const hit=await button.evaluate(el=>{
            const b=el.getBoundingClientRect(),c=el.closest('article')!.getBoundingClientRect();
            return {inside:b.left>=c.left&&b.right<=c.right+1&&b.top>=c.top&&b.bottom<=c.bottom+1,
              clickable:el.contains(document.elementFromPoint(b.left+b.width/2,b.top+b.height/2))};
          });
          expect(hit,`${theme} at ${width}px`).toEqual({inside:true,clickable:true});
        }
      }
    }
    await page.setViewportSize({width:1280,height:1000});
    const career=page.locator('article.resource-card').filter({has:page.getByRole('heading',{name:'Career',exact:true})});
    await expect(career).toContainText('岗位匹配与履历事实检查');await career.getByRole('link',{name:'查看结果',exact:true}).click();
    await expect(page.getByRole('heading',{name:'用例摘要'})).toBeVisible();
    await expect(page.getByRole('region',{name:'业务结果解读'})).toContainText('构造测试数据');
    await expect(page.locator('details.technical-records')).not.toHaveAttribute('open');
    await page.getByRole('button',{name:'查看用例详情'}).first().click();
    await page.getByRole('button',{name:'查看实际执行证据'}).click();
    await expect(page.getByRole('region',{name:'观测通道覆盖'})).toContainText('工具调用');
    await page.getByRole('button',{name:'返回用例列表'}).click();
    await page.getByRole('navigation',{name:'主导航'}).getByRole('link',{name:'已接入 Agent',exact:true}).click();
    await career.getByRole('button',{name:'开始评测'}).click();
    const dialog=page.getByRole('dialog',{name:'确认复测范围与影响'});
    await expect(dialog).toContainText('费用未知');await expect(dialog).toContainText('无外部写入');await expect(dialog).toContainText('1 个用例 / 1 次试验');
    const submit=dialog.getByRole('button',{name:'确认并发起复测'});await expect(submit).toBeDisabled();
    await dialog.getByRole('checkbox').check();await submit.click();
    await expect(page.getByRole('heading',{name:'用例摘要'})).toBeVisible();
    await expect(page.getByRole('region',{name:'业务结果解读'})).toContainText('运行创建时冻结');
    await page.screenshot({path:'../.build/discovery-product-flow.png',fullPage:true});
  }finally{
    const current=await(await request.get('/api/v1/operations/workspace-config',{headers})).json();
    await request.put('/api/v1/operations/workspace-config',{headers,data:{configuration:original.configuration,revision:current.revision}});
  }
});

test('administrator configures environment navigation and an existing Agent plan without scripts',async({page,request})=>{
  const headers={Authorization:`Bearer ${token}`};
  async function post(path:string,data:unknown){const r=await request.post(`/api/v1/${path}`,{headers,data});expect(r.ok(),await r.text()).toBeTruthy();return r.json();}
  const original=await(await request.get('/api/v1/operations/workspace-config',{headers})).json();
  const p=await post('projects',{name:'UI directory administration'});
  const a=await post('agents',{project_id:p.id,name:'Admin fixture',adapter_type:'python'});
  const av=await post(`agents/${a.id}/versions`,{version:'1',configuration:{plugin_id:'example.order.v1'}});
  const bm=await post('benchmarks',{project_id:p.id,name:'Admin cases'});
  const bv=await post(`benchmarks/${bm.id}/versions`,{version:'1',cases:[{case_key:'one',input:{order_id:'1001'},assertions:{expected_output:{order_id:'1001',status:'shipped'}}}]});
  const pv=await post('profile-versions',{project_id:p.id,name:'Admin rules',version:'1',evaluators:[{instance_id:'answer',id:'exact_match'}]});
  try{
    await page.goto('/');await page.getByLabel('访问令牌',{exact:true}).fill(token);await page.getByRole('button',{name:'进入工作台'}).click();
    await page.getByRole('link',{name:'系统设置与自检',exact:true}).click();
    await page.getByRole('button',{name:'添加环境入口',exact:true}).click();
    await page.getByLabel('目标工作台地址').fill('http://localhost:8011/#/connected-agents');
    await page.getByRole('button',{name:'登记已有接入',exact:true}).click();
    const fields=page.locator('fieldset').filter({has:page.getByLabel('中文用途')});
    await fields.getByLabel('名称',{exact:true}).fill('通过页面登记的 Agent');
    await fields.getByLabel('中文用途').fill('订单诊断');
    await fields.getByLabel('已有 Agent 版本').selectOption(av.id);await fields.getByLabel('固定测试集').selectOption(bv.id);await fields.getByLabel('评分方案',{exact:true}).selectOption(pv.id);
    await fields.getByRole('checkbox',{name:'构造测试数据',exact:true}).check();
    await fields.getByLabel('来源说明（区分实际资料和构造任务）').fill('构造订单，未经过独立人工复核。');
    await page.getByRole('button',{name:'保存环境与目录',exact:true}).click();
    await expect(page.getByRole('status')).toContainText('配置已保存');
    await page.reload();
    await page.getByLabel('访问令牌',{exact:true}).fill(token);await page.getByRole('button',{name:'进入工作台'}).click();
    await expect(page.getByRole('link',{name:'切换到验收环境',exact:true})).toBeVisible();
    await page.getByRole('navigation',{name:'主导航'}).getByRole('link',{name:'已接入 Agent',exact:true}).click();
    await expect(page.getByRole('heading',{name:'通过页面登记的 Agent',exact:true})).toBeVisible();
    await expect(page.getByText('已注册，尚未评测')).toBeVisible();
  }finally{
    const current=await(await request.get('/api/v1/operations/workspace-config',{headers})).json();
    await request.put('/api/v1/operations/workspace-config',{headers,data:{configuration:original.configuration,revision:current.revision}});
  }
});
