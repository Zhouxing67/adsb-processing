import { expect, test, type Page } from '@playwright/test';

async function loadWorkspace(page: Page, flight: boolean) {
  await page.addInitScript(() => localStorage.setItem('airport-workbench.right-sidebar-width', '240'));
  const stands = Array.from({ length: 9 }, (_, i) => ({ u: String(i + 1), v: String(i + 2), key: 0 }));
  const features = stands.map(id => ({
    type: 'Feature', geometry: { type: 'LineString', coordinates: [[116, 40], [116.001, 40]] },
    properties: { ...id, id, aeroway: 'parking_position', ref: 'A0' + id.u, geometry_length_m: 100,
      cluster_id: 1, editable_attributes: { name: 'Stand', aeroway: 'parking_position' } },
  }));
  await page.route('**/api/state', route => route.fulfill({ json: {
    graph_id: 'graph', revision: 1, flight_mode: flight, flight_count: 0, can_undo: false, can_finish: false,
    capabilities: { can_edit_graph: !flight }, node_count: 0, edge_count: stands.length,
    edges: { type: 'FeatureCollection', features }, nodes: { type: 'FeatureCollection', features: [] },
    stand_clusters: [{ c_id: 1, name: 'A', stands, stand_refs: features.map(edge => edge.properties.ref) },
      { c_id: 2, name: 'B', stands: [], stand_refs: [] }],
    topology: { component_count: 1, largest_component: 10, dangling_count: 0, components: [] },
  } }));
  await page.route('**/api/match-issues', route => route.fulfill({ json: { flight_keys: [] } }));
  await page.goto('/');
}

for (const flight of [true, false]) {
  test((flight ? 'flight' : 'graph') + ' inspector preserves context on collapse and reopens for new selections', async ({ page }) => {
    await loadWorkspace(page, flight);
    const rail = page.locator('.right-rail');
    const button = (name: string) => page.getByRole('button', { name, exact: true });
    const toggle = button('切换右侧栏');
    await expect(rail).toHaveCount(0);
    await expect(button('搜索')).toBeVisible({ timeout: 15000 });
    await button('搜索').click();
    const select = async (id: string) => {
      await page.getByPlaceholder('节点 ID 或边 ID').fill(id);
      await button('选中').click();
      await expect(rail.getByRole('heading', { name: id })).toBeVisible();
    };
    await select('1—2[0]');
    await expect(rail.locator('aside > header')).toHaveCSS('height', '56px');
    await expect(rail).toHaveCSS('width', '240px');
    await expect(page.getByRole('separator', { name: '调整右侧栏宽度' })).toBeVisible();
    const draft = rail.locator('.property-form label').filter({ hasText: 'name' }).locator('input');
    if (!flight) await draft.fill('draft');
    await toggle.click();
    await expect(rail).toBeHidden();
    await expect(toggle).toHaveAttribute('aria-expanded', 'false');
    await expect(page.getByRole('separator', { name: '调整右侧栏宽度' })).toHaveCount(0);
    await toggle.click();
    if (!flight) await expect(draft).toHaveValue('draft');
    await toggle.click();
    await select('2—3[0]');
    await toggle.click();
    await select('2—3[0]');
    await button('关闭要素详情').click();
    await expect(rail).toHaveCount(0);
    await expect(toggle).toHaveCount(0);
    await page.keyboard.press('Escape');
    await button('拓扑检查').click();
    await page.getByRole('heading', { name: '逐机位组检查' }).locator('../..').getByRole('button', { name: '开始' }).click();
    const filter = rail.getByLabel('筛选机位');
    await filter.fill('A09');
    await toggle.click();
    await toggle.click();
    await expect(filter).toHaveValue('A09');
    await expect(rail.getByTitle('机位详情')).toHaveCount(1);
    expect(await rail.locator('header, .workbench-scroll-viewport, .workbench-panel-section')
      .evaluateAll(nodes => nodes.every(el => el.scrollWidth <= el.clientWidth))).toBe(true);
    await rail.getByTitle('机位详情').click();
    await rail.getByRole('button', { name: /返回 A/ }).click();
    await expect(button('关闭机位组检查')).toBeVisible();
    await toggle.click();
    await button('下一个逐机位组检查').click();
    await expect(rail.getByText('当前机位组无匹配边')).toBeVisible();
    await button('关闭机位组检查').click();
    await expect(rail).toHaveCount(0);
    await expect(toggle).toHaveCount(0);
  });
}

test('routing opens its own inspector, reports a preview failure and exits', async ({ page }) => {
  await page.route('**/api/graph/routing-preview', route => route.fulfill({
    status: 500, json: { detail: { code: 'preview_failed', message: '运行图计算失败', context: {} } },
  }));
  await loadWorkspace(page, false);
  await page.getByRole('button', { name: '编辑图', exact: true }).click();
  await page.getByRole('button', { name: '运行图', exact: true }).click();
  const rail = page.locator('.right-rail');
  await expect(rail.getByRole('alert')).toContainText('运行图计算失败');
  await rail.getByRole('button', { name: '退出运行图' }).click();
  await expect(rail).toHaveCount(0);
});

test('a collapsed confirmation cannot submit or cancel with keyboard shortcuts', async ({ page }) => {
  await page.goto('/tests/state-browser/graph-regressions.html?confirmation');
  const toggle = page.getByRole('button', { name: '切换右侧栏' });
  const rail = page.locator('.right-rail');
  await expect(rail.getByText('删除派生边')).toBeVisible();
  await toggle.click();
  await expect(rail).toBeHidden();
  await page.getByTestId('canvas').click();
  await page.keyboard.press('Enter');
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('decision')).toHaveText('pending');
  await toggle.click();
  await expect(rail).toBeVisible();
  await page.getByTestId('canvas').click();
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('decision')).toHaveText('cancelled');
  await expect(rail).toHaveCount(0);
});
