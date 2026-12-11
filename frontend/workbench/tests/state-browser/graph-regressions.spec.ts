import { test, expect } from '@playwright/test';

function preview(id: string) {
  const endpoint = { active_position: [116, 40], action: 'reuse_node' };
  return { can_submit: true, revision: 1, source: { source_id: id }, start: endpoint, end: endpoint,
    coverage: { status: 'uncovered', all_covered_geometries: [], missing_geometries: [], covered_geometries: [] } };
}
for (const action of ['cancel', 'switch tool', 'switch back', 'conflict']) {
  test(`late source preview cannot restore a submission after ${action}`, async ({ page }) => {
    let release!: () => void;
    const pending = new Promise<void>(resolve => { release = resolve; });
    let confirmations = 0;
    await page.route('**/api/derive-source-preview', async route => {
      await pending;
      await route.fulfill({ json: preview('A') });
    });
    await page.route('**/api/derive-source-confirm', route => { confirmations++; return route.fulfill({ json: {} }); });
    await page.goto('/tests/state-browser/graph-regressions.html');
    const request = page.waitForRequest('**/api/derive-source-preview');
    await page.getByRole('button', { name: 'preview A', exact: true }).click();
    await request;
    await page.getByRole('button', { name: action, exact: true }).click();
    release();
    await expect(page.getByTestId('settled')).toHaveText('1');
    await expect(page.getByTestId('preview')).toHaveText('none');
    await expect(page.getByTestId('can-submit')).toHaveText('false');
    await expect(page.getByTestId('pick-mode')).toHaveText('source');
    await page.getByRole('button', { name: 'confirm', exact: true }).click();
    await expect(page.getByTestId('confirmed')).toHaveText('1');
    expect(confirmations).toBe(0);
  });
}

test('a fresh source preview survives a late response from the cancelled request', async ({ page }) => {
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/derive-source-preview', async route => {
    const id = route.request().postDataJSON().source_id;
    if (id === 'A') await pending;
    await route.fulfill({ json: preview(id) });
  });
  await page.route('**/api/derive-source-confirm', route => route.fulfill({ json: { message: 'done' } }));
  await page.route('**/api/state', route => route.fulfill({ json: { revision: 2 } }));
  await page.goto('/tests/state-browser/graph-regressions.html');
  const request = page.waitForRequest('**/api/derive-source-preview');
  await page.getByRole('button', { name: 'preview A', exact: true }).click();
  await request;
  await page.getByRole('button', { name: 'cancel', exact: true }).click();
  await page.getByRole('button', { name: 'preview B', exact: true }).click();
  await expect(page.getByTestId('preview')).toHaveText('B');
  release();
  await expect(page.getByTestId('settled')).toHaveText('2');
  await expect(page.getByTestId('preview')).toHaveText('B');
  const confirm = page.waitForRequest('**/api/derive-source-confirm');
  await page.getByRole('button', { name: 'confirm', exact: true }).click();
  expect((await confirm).postDataJSON().source_id).toBe('B');
});

test('diagnostics distinguish pending, failed and successful zero results and allow retry', async ({ page }) => {
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  let requests = 0;
  await page.route('**/api/topology-diagnostics?**', async route => {
    requests++;
    if (requests === 1) {
      await pending;
      await route.fulfill({ status: 500, json: { detail: { message: '诊断服务不可用', code: 'INTERNAL_ERROR', context: {} } } });
    } else await route.fulfill({ json: { revision: 1, sharp_turns: [], complex_junctions: [], max_turn_angle_deg: 130, short_edge_m: 60 } });
  });
  await page.goto('/tests/state-browser/graph-regressions.html?diagnostics');
  await expect(page.getByRole('status')).toHaveText('正在读取诊断…');
  await expect(page.getByRole('button', { name: /受阻转角/ })).toHaveCount(0);
  release();
  await expect(page.getByRole('alert')).toContainText('诊断服务不可用');
  await expect(page.getByRole('button', { name: /受阻转角/ })).toHaveCount(0);
  await page.getByRole('button', { name: '重试', exact: true }).click();
  await expect(page.getByRole('alert')).toHaveCount(0);
  await expect(page.getByRole('button', { name: /受阻转角.*0/ })).toBeDisabled();
  await expect(page.getByRole('button', { name: /复杂路口.*0/ })).toBeDisabled();
  expect(requests).toBe(2);
});

test('flight workflow neither renders nor requests unsupported diagnostics', async ({ page }) => {
  let requests = 0;
  await page.route('**/api/topology-diagnostics?**', route => { requests++; return route.fulfill({ json: {} }); });
  await page.goto('/tests/state-browser/graph-regressions.html?diagnostics&flight');
  await expect(page.locator('#root')).toBeAttached();
  // Wait for the React component to commit, including its disabled query observer.
  await page.waitForFunction(() => document.getElementById('root')?.getAttribute('data-ready') === 'true');
  await expect(page.getByRole('heading', { name: '路径匹配诊断（130°）', exact: true })).toHaveCount(0);
  expect(requests).toBe(0);
});


for (const status of [409, 500]) test(`cancelled pending preview releases busy state and ignores late ${status}`, async ({ page }) => {
  let release!: () => void;
  let finished!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  const completed = new Promise<void>(resolve => { finished = resolve; });
  await page.route('**/api/derive-source-preview', async route => {
    if (route.request().postDataJSON().source_id === 'A') {
      await pending;
      try { await route.fulfill({ status, json: { detail: { code: 'REVISION_CONFLICT', message: 'expired', context: { current_revision: 2 } } } }); }
      finally { finished(); }
    } else await route.fulfill({ json: preview('B') });
  });
  await page.goto('/tests/state-browser/graph-regressions.html');
  const request = page.waitForRequest('**/api/derive-source-preview');
  await page.getByRole('button', { name: 'preview A', exact: true }).click();
  await request;
  await expect(page.getByTestId('busy-overlay')).toBeVisible();
  await page.getByRole('button', { name: 'cancel', exact: true }).click();
  // The server response remains blocked; cancellation must already unblock the workspace.
  await expect(page.getByTestId('busy-overlay')).toHaveCount(0);
  await expect(page.getByTestId('settled')).toHaveText('1');
  await page.getByRole('button', { name: 'preview B', exact: true }).click();
  await expect(page.getByTestId('preview')).toHaveText('B');
  release();
  await completed;
  await expect(page.getByTestId('preview')).toHaveText('B');
  await expect(page.getByTestId('global-error')).toBeEmpty();
  await expect(page.getByTestId('conflict')).toHaveText('0');
  await expect(page.getByTestId('global-status')).toContainText('来源线 B');
});
