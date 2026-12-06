import { expect, test } from '@playwright/test';

test('graph editor is a single React application and edits properties', async ({ page }) => {
  const requests: string[] = [];
  page.on('request', request => requests.push(new URL(request.url()).pathname));
  await page.goto('/');
  await expect(page.getByText('2 节点 · 1 边')).toBeVisible();
  await page.getByRole('button', { name: '编辑图', exact: true }).click();
  await expect(page.getByRole('navigation', { name: '编辑工具' })).toBeVisible();
  await expect(page.getByRole('button', { name: /删除 \/ 简化/ })).toBeVisible();
  expect(requests).not.toContain('/api/flights');
  await page.getByRole('button', { name: /搜索/ }).click();
  await page.getByPlaceholder('节点 ID 或完整边 ID').fill('1—2 · 0');
  await page.getByRole('button', { name: '选中', exact: true }).click();
  await expect(page.locator('.details')).toBeVisible();
  await page.locator('.property-form label').filter({ hasText: 'name' }).locator('input').fill('Updated Stand');
  await page.getByRole('button', { name: '保存属性', exact: true }).click();
  await expect(page.getByRole('button', { name: /撤销/ })).toBeEnabled();
  await expect.poll(async () => (await (await page.request.get('/api/state')).json()).edges.features[0].properties.name).toBe('Updated Stand');
  await page.getByRole('button', { name: /撤销/ }).click();
  await expect.poll(async () => (await (await page.request.get('/api/state')).json()).edges.features[0].properties.name).toBe('Stand A');
});

test('topology panel and inspector layer controls remain available', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('radio', { name: '无底图' })).toBeChecked();
  await expect(page.getByRole('checkbox', { name: /中间节点/ })).not.toBeChecked();
  await page.getByRole('button', { name: /拓扑检查/ }).click();
  await expect(page.getByRole('heading', { name: '拓扑概览' })).toBeVisible();
  await page.getByRole('button', { name: '编辑图', exact: true }).click();
  await expect(page.getByRole('heading', { name: '拓扑概览' })).toBeVisible();
  await expect(page.getByRole('navigation', { name: '编辑工具' })).toBeVisible();
  await page.getByRole('button', { name: '开启转角测量', exact: true }).click();
  await expect(page.getByRole('button', { name: '关闭转角测量', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await page.getByRole('tab', { name: '图层' }).click();
  await expect(page.getByRole('radio', { name: '无底图' })).toBeChecked();
});

test('editing auto-opens collapsed right rail on selection and guards empty search', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('.right-rail')).toHaveCount(0);
  await page.getByRole('button', { name: /搜索/ }).click();
  await page.getByRole('button', { name: '选中', exact: true }).click();
  await expect(page.locator('.status')).toContainText('请输入节点 ID 或边 ID');
  await expect(page.locator('.details')).toHaveCount(0);
  await page.getByPlaceholder('节点 ID 或完整边 ID').fill('1—2 · 0');
  await page.getByRole('button', { name: '选中', exact: true }).click();
  await expect(page.locator('.details')).toBeVisible();
  await expect(page.locator('.property-form').getByRole('combobox')).toBeVisible();
});

test('direct map click selects both edges and top-pane nodes without pointer interception', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('checkbox', { name: /中间节点/ }).click();
  const mapEl = page.locator('#map[data-map-engine="deckgl"]');
  await expect(mapEl).toBeVisible();
  const mapBox = await mapEl.boundingBox();
  expect(mapBox).not.toBeNull();
  // Node 1 is fitted at the left 24px padding anchor on the horizontal edge.
  await page.mouse.click(mapBox!.x + 24, mapBox!.y + mapBox!.height / 2);
  await expect(page.locator('.details')).toBeVisible();
  await page.getByRole('button', { name: '关闭要素详情' }).click();
  await page.mouse.click(mapBox!.x + mapBox!.width / 2, mapBox!.y + mapBox!.height / 2);
  await expect(page.locator('.details')).toContainText('1—2 · 0');
});
