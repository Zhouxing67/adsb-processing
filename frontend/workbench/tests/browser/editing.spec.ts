import { expect, test } from '@playwright/test';

test('graph editor is a single React application and edits properties', async ({ page }) => {
  const requests: string[] = [];
  page.on('request', request => requests.push(new URL(request.url()).pathname));
  await page.goto('/');
  await expect(page.getByText('2 个节点，1 条边')).toBeVisible();
  await page.getByRole('button', { name: '编辑图', exact: true }).click();
  await expect(page.getByRole('navigation', { name: '编辑工具' })).toBeVisible();
  await expect(page.getByRole('button', { name: /^删除/ })).toBeVisible();
  expect(requests).not.toContain('/api/flights');
  await page.getByRole('button', { name: /搜索/ }).click();
  await page.getByPlaceholder('节点 ID 或边 ID').fill('1—2[0]');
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
  await page.getByPlaceholder('节点 ID 或边 ID').fill('1—2[0]');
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
  await expect(page.locator('.details')).toContainText('1—2[0]');
});


test('graph workflow browses and edits without starting flight queries', async ({ page }) => {
  const foreign: string[] = [];
  page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if (/^\/api\/(flights|flight-selection|matches|match-issues|routes|od-backfill)(?:\/|$)/.test(path)) foreign.push(path);
  });
  await page.goto('/');
  const sources = page.getByRole('checkbox', { name: /来源线/ });
  await expect(sources).toBeVisible();
  await Promise.all([page.waitForResponse(response => new URL(response.url()).pathname === '/api/source-edges' && response.ok()), sources.check()]);
  await sources.uncheck();
  await page.getByRole('button', { name: '搜索', exact: true }).click();
  await page.getByPlaceholder('节点 ID 或边 ID').fill('1');
  await page.getByRole('button', { name: '选中', exact: true }).click();
  await expect(page.locator('.details')).toBeVisible();
  await page.getByRole('button', { name: '编辑图', exact: true }).click();
  await expect(page.getByRole('button', { name: '保存', exact: true })).toBeVisible();
  expect(foreign).toEqual([]);
});


test('actual graph root never initializes flight split layout while browsing or editing', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('airport-workbench.map-split-width', '65');
    const accesses: string[] = [];
    const get = Storage.prototype.getItem;
    const set = Storage.prototype.setItem;
    Storage.prototype.getItem = function(key) { accesses.push(key); return get.call(this, key); };
    Storage.prototype.setItem = function(key, value) { accesses.push(key); return set.call(this, key, value); };
    Object.assign(window, { layoutStorageAccesses: accesses });
  });
  await page.goto('/');
  await expect(page.locator('#map')).toBeVisible();
  await page.getByRole('button', { name: '编辑图', exact: true }).click();
  await expect(page.getByRole('navigation', { name: '编辑工具' })).toBeVisible();
  await page.getByRole('button', { name: '退出编辑', exact: true }).click();
  await page.getByRole('button', { name: '搜索', exact: true }).click();
  await page.getByPlaceholder('节点 ID 或边 ID').fill('1');
  await page.getByRole('button', { name: '选中', exact: true }).click();
  await expect(page.locator('.details')).toBeVisible();
  await expect(page.getByTestId('workspace-split-handle')).toHaveCount(0);
  const accesses = await page.evaluate(() =>
    (window as unknown as { layoutStorageAccesses: string[] }).layoutStorageAccesses);
  expect(accesses).not.toContain('airport-workbench.map-split-width');
});
test('routing preview highlights a chain, applies both roles and undoes once', async ({ page }) => {
  const state = async () => (await page.request.get('/api/state')).json();
  const send = async (path: string, body: object) => {
    const res = await page.request.post('/api/'+path, {data:{expected_revision:(await state()).revision, ...body}});
    expect(res.ok(), await res.text()).toBeTruthy();
  };
  try {
    await send('update-edge',{edge:{u:'1',v:'2',key:0},attributes:{aeroway:'taxiway'}});
    await send('draw-connection',{start:'1',end_position:[116.585,40.07],aeroway:'runway',ref:'09/27'});
    await send('draw-connection',{start:'2',end_position:[116.600,40.07],aeroway:'taxiway'});
    const revision=(await state()).revision;
    await page.goto('/');
    await page.getByRole('button',{name:'编辑图',exact:true}).click();
    await page.getByRole('button',{name:'运行图',exact:true}).click();
    await expect(page.getByText('4 个有向状态')).toBeVisible();
    const map = page.locator('#map');
    const box = (await map.boundingBox())!;
    await page.mouse.move(box.x+box.width/2,box.y+box.height/2);
    await expect(map).toContainText("1—2[0]");
    await page.mouse.click(box.x+box.width/2,box.y+box.height/2);
    await expect(page.getByText('已选 1 条滑行道')).toBeVisible();
    await page.getByRole('button',{name:'选择连续段'}).click();
    await expect(page.getByText('已选 2 条滑行道')).toBeVisible();
    await page.getByRole('combobox',{name:'运行用途'}).click();
    await page.getByRole('option',{name:'跑道穿越道'}).click();
    await expect(page.getByText(/缺少跑道另一侧穿越边/)).toBeVisible();
    await expect(page.getByText('跑道穿越道',{exact:true}).first()).toBeVisible();
    await page.getByRole('combobox',{name:'运行用途'}).click();
    await page.getByRole('option',{name:'快速脱离道'}).click();
    await page.getByRole('button',{name:'离港图',exact:true}).click();
    await expect(page.getByText('2 个有向状态')).toBeVisible();
    expect((await state()).revision).toBe(revision);
    await page.getByRole('button',{name:'进港图',exact:true}).click();
    await expect(page.getByText('4 个有向状态')).toBeVisible();
    await page.getByRole('button',{name:'应用标注'}).click();
    await expect.poll(async () => (await state()).revision).toBe(revision+1);
    await expect(page.getByText('已选 0 条滑行道')).toBeVisible();
    await page.getByRole('button',{name:/撤销/}).click();
    await expect.poll(async () => (await state()).revision).toBe(revision+2);
    await page.getByRole('button',{name:'离港图',exact:true}).click();
    await expect(page.getByText('4 个有向状态')).toBeVisible();
  } finally {
    while ((await state()).can_undo) await send('undo',{});
  }
});
