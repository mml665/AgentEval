import { test, expect, type Page } from '@playwright/test';

const token = 'local-browser-test-token-only';
async function login(page: Page) {
  await page.goto('/#/prototype-journey');
  await page.getByLabel('访问令牌', { exact: true }).fill(token);
  await page.getByRole('button', { name: '进入工作台' }).click();
  await expect(page.getByRole('heading', { name: 'Career · 从失败到修复对比' })).toBeVisible();
  await expect(page).not.toHaveURL(/project_id=/);
}
async function phase(page: Page, index: number, name: string) {
  await page.getByRole('navigation', { name: '失败修复步骤' }).getByRole('button', { name: `${index}. ${name}`, exact: true }).click();
}

test('real historical Career failure traverses the prototype without creating runs or formal labels', async ({ page }) => {
  const writes: string[] = [];
  page.on('request', r => { if (r.method() === 'POST' && /\/api\/v1\/(evaluations|quality\/issues)/.test(r.url())) writes.push(r.url()); });
  await login(page);
  await expect(page.getByText('组件执行完成，但原始版本返回了空文档集合。', { exact: false })).toBeVisible();
  await page.getByRole('button', { name: '核对原始执行证据', exact: true }).click();
  await expect(page.getByText('career.BM25Index.search', { exact: true })).toBeVisible();
  await page.getByRole('checkbox', { name: '我已核对查询、参考资料与实际检索记录。' }).check();
  await page.getByRole('button', { name: '进入连续复核视图' }).click();
  await page.getByRole('button', { name: '提交本条原型复核' }).click();
  await expect(page.getByRole('alert')).toContainText('空白或暂存不算已复核');
  await page.getByRole('checkbox', { name: '盲评布局：隐藏自动分数和版本身份' }).check();
  await expect(page.getByText('自动判断：', { exact: false })).toHaveCount(0);
  await expect(page.locator('body')).not.toContainText('0791f213-3a4b-4d53-afaf-44caf51bb09a');
  await page.getByLabel('复核结论', { exact: true }).selectOption('failed');
  await page.getByLabel('证据理由（至少 8 个字）').fill('查询要求相关官方资料，实际检索返回空集合。');
  await page.getByRole('button', { name: '提交本条原型复核' }).click();
  await expect(page.getByText('已提交，原始意见保留')).toBeVisible();
  await page.getByRole('checkbox', { name: '盲评布局：隐藏自动分数和版本身份' }).uncheck();
  await page.getByRole('button', { name: '继续关联问题' }).click();
  await page.getByLabel('负责人（原型说明）').fill('原型体验角色');
  await page.getByRole('button', { name: '创建并关联原型问题' }).click();
  await expect(page.getByText('发生记录 1 条 · 独立用例 1 条 · 受影响用户数未知')).toBeVisible();
  await page.getByRole('button', { name: '继续形成回归草稿' }).click();
  await expect(page.getByLabel('预期行为（必须主动填写）')).toBeEmpty();
  await page.getByRole('button', { name: '保存回归草稿', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('实际输出只作参考');
  await page.getByLabel('预期行为（必须主动填写）').fill('Top 1 应包含 fastapi-features.md，大小写差异不应导致漏召回。');
  await page.getByRole('checkbox', { name: '我已根据参考证据确认预期行为，实际输出没有被当作标准答案。' }).check();
  await page.getByRole('button', { name: '保存回归草稿', exact: true }).click();
  await page.reload();
  await page.getByLabel('访问令牌', { exact: true }).fill(token);
  await page.getByRole('button', { name: '进入工作台' }).click();
  await expect(page.getByRole('heading', { name: '用业务条件形成回归草稿' })).toBeVisible();
  await expect(page.getByLabel('预期行为（必须主动填写）')).toHaveValue(/Top 1/);
  await page.getByRole('button', { name: '继续查看新版本复测' }).click();
  await expect(page.getByRole('button', { name: '发起新复测（待正式接线）' })).toBeDisabled();
  await page.getByLabel('修复说明', { exact: true }).fill('将查询与候选文档统一大小写规范化，仅验证当前组件样例。');
  await page.getByRole('button', { name: '关联已有真实候选结果' }).click();
  await page.getByRole('button', { name: '进入同一用例并排比较' }).click();
  await expect(page.locator('.journey-comparison')).toContainText('空集合');
  await expect(page.locator('.journey-comparison')).toContainText('fastapi-features.md');
  await expect(page.getByRole('button', { name: '更新问题验证状态' })).toBeDisabled();
  await page.getByRole('button', { name: '核对候选并补充原型复核' }).click();
  await expect(page.getByLabel('执行条目', { exact: true })).toHaveValue('1');
  await page.getByLabel('复核结论', { exact: true }).selectOption('passed');
  await page.getByLabel('证据理由（至少 8 个字）').fill('修复候选返回指定相关文档，满足当前检索开发条件。');
  await page.getByRole('button', { name: '提交本条原型复核' }).click();
  await page.getByRole('button', { name: '返回并排比较', exact: true }).click();
  await expect(page.getByLabel('实验名称', { exact: true })).toHaveValue('Career 检索大小写修复对比');

  await page.getByRole('button', { name: '记录已核对比较' }).click();
  await page.getByRole('button', { name: '更新问题验证状态' }).click();
  await page.getByRole('checkbox', { name: '我确认该验证仅覆盖本条用例与发生记录，不代表全部问题或正式业务已经解决。' }).check();
  await page.getByRole('button', { name: '记录该次修复验证' }).click();
  await expect(page.getByRole('status')).toContainText('该发生记录已验证，问题范围待确认');
  await expect(page.locator('.journey-context')).toContainText('正式验收：证据不足');
  expect(writes).toEqual([]);
  await page.screenshot({ path: '../.build/career-journey-prototype.png', fullPage: true });
  await phase(page, 5, '保存回归用例');
  await page.getByLabel('预期行为（必须主动填写）').fill('修改后的预期仍需重新确认与保存，不能沿用旧验证。');
  await page.getByRole('checkbox', { name: '我已根据参考证据确认预期行为，实际输出没有被当作标准答案。' }).check();
  await expect(page.getByRole('button', { name: '继续查看新版本复测' })).toBeDisabled();
  await phase(page, 8, '更新问题状态');
  await expect(page.getByRole('status')).toContainText('需重新验证');
});

test('drafts are not reviews, conflicting opinions and arbitration remain separate', async ({ page }) => {
  await login(page);
  await phase(page, 3, '人工确认');
  await page.getByLabel('复核结论', { exact: true }).selectOption('failed');
  await page.getByLabel('证据理由（至少 8 个字）').fill('暂存不应自动计为已提交复核记录。');
  await page.getByRole('button', { name: '暂存意见' }).click();
  await expect(page.getByText('已提交 0/4 份原型意见；暂存不计入完成。2 条执行 / 1 个独立用例。')).toBeVisible();
  await page.getByRole('button', { name: '提交本条原型复核' }).click();
  await page.getByLabel('原型复核角色', { exact: true }).selectOption('B');
  await page.getByLabel('复核结论', { exact: true }).selectOption('unknown');
  await page.getByLabel('证据理由（至少 8 个字）').fill('另一位原型角色认为还缺少独立参考核验。');
  await page.getByRole('button', { name: '提交本条原型复核' }).click();
  await page.getByText('争议仲裁演示（不覆盖原始意见）', { exact: true }).click();
  await page.getByLabel('仲裁结论', { exact: true }).selectOption('unknown');
  await page.getByLabel('仲裁理由', { exact: true }).fill('争议尚未消除，继续保留证据不足结论。');
  await page.getByRole('button', { name: '追加仲裁意见' }).click();
  await expect(page.getByText('角色 A：不通过 · 暂存不应自动计为已提交复核记录。')).toBeVisible();
  await expect(page.getByText('角色 B：证据不足 · 另一位原型角色认为还缺少独立参考核验。')).toBeVisible();
  await page.getByRole('checkbox', { name: '仅看待复核', exact: true }).check();
  await expect(page.getByLabel('执行条目', { exact: true })).toHaveValue('1');
  await phase(page, 8, '更新问题状态');
  await page.getByRole('button', { name: '记录该次修复验证' }).click();
  await expect(page.getByRole('alert')).toContainText('未决争议');
});

test('prototype review and comparison fit mobile and keep draft changes unverified', async ({ page }) => {
  await login(page);
  for (const width of [1280, 768, 390]) {
    await page.setViewportSize({ width, height: 1000 });
    for (const [index, name] of [[3, '人工确认'], [5, '保存回归用例'], [7, '并排比较']] as const) {
      await phase(page, index, name);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBeTruthy();
    }
  }
  await phase(page, 5, '保存回归用例');
  await expect(page.getByLabel('预期行为（必须主动填写）')).toBeEmpty();
  await expect(page.getByRole('button', { name: '继续查看新版本复测' })).toBeDisabled();
  await page.screenshot({ path: '../.build/career-journey-mobile.png', fullPage: true });
});
