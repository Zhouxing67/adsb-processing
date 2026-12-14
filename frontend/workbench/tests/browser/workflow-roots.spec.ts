import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';
import ts from 'typescript';

// Stop polling before closing the context used by in-flight route.fetch calls.
test.afterEach(async ({ page }) => {
  await page.goto('about:blank');
  await page.unrouteAll({ behavior: 'wait' });
});

type Workflow = 'graph' | 'flight';
type Fault = false | 'root' | 'topology' | 'routes';
const layoutNames = { graph: 'useGraphWorkspaceLayout', flight: 'useFlightWorkspaceLayout' };

function instrumentLayouts(code: string): string {
  const source = ts.createSourceFile('layout.js', code, ts.ScriptTarget.Latest, true, ts.ScriptKind.JS);
  const insertions = source.statements.flatMap(node => {
    if (!ts.isFunctionDeclaration(node) || !node.name || !node.body
      || !Object.values(layoutNames).includes(node.name.text)) return [];
    return [{ at: node.body.getStart(source) + 1,
      text: `window.dispatchEvent(new CustomEvent('layout-hook-call', {detail: '${node.name.text}'}));` }];
  });
  expect(insertions).toHaveLength(2);
  return insertions.sort((a, b) => b.at - a.at).reduce(
    (result, item) => result.slice(0, item.at) + item.text + result.slice(item.at), code);
}

function injectForbiddenLayout(code: string, workflow: Workflow, name: string): string {
  const source = ts.createSourceFile('root.js', code, ts.ScriptTarget.Latest, true, ts.ScriptKind.JS);
  const matches: (ts.FunctionDeclaration | ts.FunctionExpression)[] = [];
  function visit(node: ts.Node) {
    if (ts.isFunctionDeclaration(node) && node.name?.text === name) matches.push(node);
    if (ts.isFunctionExpression(node)) {
      const owner = ts.isCallExpression(node.parent) ? node.parent.parent : node.parent;
      const binding = ts.isVariableDeclaration(owner) ? owner.name.getText(source) : node.name?.text;
      if (binding === name) matches.push(node);
    }
    ts.forEachChild(node, visit);
  }
  visit(source);
  expect(matches).toHaveLength(1);
  const root = matches[0];
  if (!root.body) throw new Error(`Missing body for ${name}`);
  const at = root.body.getStart(source) + 1;
  const forbidden = layoutNames[workflow === 'flight' ? 'graph' : 'flight'];
  const call = `useForbiddenLayout({topologyOpen: false, hasRightContext: false,
    currentView: 'map', onSelectView: () => {}});`;
  return `import { ${forbidden} as useForbiddenLayout } from '/src/app/useWorkspaceLayout.ts';\n`
    + code.slice(0, at) + call + code.slice(at);
}

async function mountActualRoot(page: Page, workflow: Workflow, fault: Fault) {
  await page.addInitScript(() => {
    const calls: string[] = [];
    window.addEventListener('layout-hook-call', event => calls.push((event as CustomEvent<string>).detail));
    Object.assign(window, { layoutHookCalls: calls });
  });
  const backend = workflow === 'graph' ? 8891 : 8892;
  await page.route(/^http:\/\/127\.0\.0\.1:8894\/api\//, async route => {
    const url = new URL(route.request().url());
    url.port = String(backend);
    const response = await route.fetch({ url: url.toString() });
    await route.fulfill({ response });
  });
  await page.route('**/src/app/useWorkspaceLayout.ts*', async route => {
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    await route.fulfill({ response, body: instrumentLayouts(await response.text()) });
  });
  if (fault) {
    const target = fault === 'topology' ? { path: 'features/surface/TopologyPanel', name: 'TopologyPanel' }
      : fault === 'routes' ? { path: 'features/routes/RouteWorkspace', name: 'WorkspaceRouteLibraryPanel' }
        : { path: `app/${workflow === 'flight' ? 'FlightWorkspace' : 'GraphWorkspace'}`,
          name: workflow === 'flight' ? 'FlightWorkspace' : 'GraphWorkspace' };
    await page.route(`**/src/${target.path}.tsx*`, async route => {
      const response = await route.fetch();
      expect(response.ok()).toBe(true);
      await route.fulfill({ response, body: injectForbiddenLayout(await response.text(), workflow, target.name) });
    });
  }
  await page.goto('/');
  await expect(page.locator('#map')).toBeVisible();
}

async function readCalls(page: Page) {
  return page.evaluate(() => [...new Set(
    (window as unknown as { layoutHookCalls: string[] }).layoutHookCalls)].sort());
}

function assertLayoutIsolation(calls: string[], workflow: Workflow) {
  expect(calls, `${workflow} root must initialize only its own layout hook`).toEqual([layoutNames[workflow]]);
}

async function checkCumulative(page: Page, workflow: Workflow, stage: string) {
  await test.step(`layout isolation after ${stage}`, async () => {
    assertLayoutIsolation(await readCalls(page), workflow);
  });
}

async function openTopology(page: Page) {
  await page.getByRole('button', { name: '拓扑检查', exact: true }).click();
  await expect(page.getByRole('heading', { name: '拓扑概览' })).toBeVisible();
}

async function openRoutes(page: Page) {
  await page.getByRole('button', { name: '路径库', exact: true }).click();
  await expect(page.locator('.route-library-panel')).toBeVisible();
}

for (const workflow of ['graph', 'flight'] as const) {
  test(`F8 toggles the ${workflow} header without losing help or workspace height`, async ({ page }) => {
    await mountActualRoot(page, workflow, false);
    const header = page.getByText('Airport Workbench', { exact: true });
    const workspace = page.locator('main.workspace');
    const handle = page.getByRole('separator', { name: '调整左侧栏宽度' });
    await expect(header).toBeVisible();
    const height = await workspace.evaluate(element => element.clientHeight);
    await page.keyboard.press('F8');
    await expect(header).toBeHidden();
    await expect(workspace).toHaveCSS('height', `${height + 56}px`);
    await expect(handle).toHaveCSS('top', '0px');
    const left = await workspace.evaluate(element => element.getBoundingClientRect().left);
    await page.mouse.move(left, 12);
    await page.mouse.down();
    await page.mouse.move(left + 30, 12);
    await page.mouse.up();
    await expect.poll(() => workspace.evaluate(element => element.getBoundingClientRect().left)).toBe(left + 30);
    await page.keyboard.press('?');
    await expect(page.getByRole('alertdialog')).toContainText('F8');
    await page.keyboard.press('Escape');
    await page.reload();
    await expect(page.locator('#map')).toBeVisible();
    await expect(header).toBeHidden();
    await page.keyboard.press('F8');
    await expect(header).toBeVisible();
    await expect(workspace).toHaveCSS('height', `${height}px`);
    await expect(handle).toHaveCSS('top', '56px');
  });

  test(`actual ${workflow} root initializes only its own layout hook through transitions`, async ({ page }) => {
    const injection = process.env.WORKFLOW_LAYOUT_FAULT;
    const fault: Fault = injection === workflow ? 'root'
      : injection === `${workflow}:topology` ? 'topology'
        : injection === `${workflow}:routes` ? 'routes' : false;
    await mountActualRoot(page, workflow, fault);
    await checkCumulative(page, workflow, 'initial mount');
    await openTopology(page);
    await checkCumulative(page, workflow, 'opening topology');
    await page.getByRole('button', { name: '拓扑检查', exact: true }).click();
    await expect(page.getByRole('heading', { name: '拓扑概览' })).toHaveCount(0);
    await checkCumulative(page, workflow, 'closing topology');
    if (workflow === 'graph') {
      await page.getByRole('button', { name: '编辑图', exact: true }).click();
      await expect(page.getByRole('navigation', { name: '编辑工具' })).toBeVisible();
      await checkCumulative(page, workflow, 'entering graph editing');
      await page.getByRole('button', { name: '退出编辑', exact: true }).click();
      await expect(page.getByRole('navigation', { name: '编辑工具' })).toHaveCount(0);
      await checkCumulative(page, workflow, 'leaving graph editing');
    } else {
      await openRoutes(page);
      await checkCumulative(page, workflow, 'opening route library');
      await page.getByRole('button', { name: '航班', exact: true }).click();
      await expect(page.locator('#flight-sheet')).toBeVisible();
      await checkCumulative(page, workflow, 'opening flight catalogue');
      await page.getByRole('button', { name: '查看观测记录', exact: true }).first().click();
      await expect(page.locator('.observations-view')).toBeVisible();
      await checkCumulative(page, workflow, 'opening observations');
      await page.getByRole('button', { name: '地图', exact: true }).dragTo(page.locator('.workspace'), { targetPosition: { x: 120, y: 240 } });
      await expect(page.getByTestId('workspace-split-handle')).toBeVisible();
      await checkCumulative(page, workflow, 'entering split view');
      await page.getByRole('button', { name: '地图', exact: true }).dragTo(page.getByRole('navigation', { name: '航班主视图' }));
      await expect(page.getByTestId('workspace-split-handle')).toHaveCount(0);
      await checkCumulative(page, workflow, 'leaving split view');
      await page.getByRole('button', { name: '地图', exact: true }).click();
      await expect(page.locator('#map')).toBeVisible();
      await checkCumulative(page, workflow, 'returning to map');
    }
  });

  test(`gate rejects an extra opposite layout hook in the actual ${workflow} root`, async ({ page }) => {
    await mountActualRoot(page, workflow, 'root');
    const calls = await readCalls(page);
    expect(calls).toEqual(Object.values(layoutNames).sort());
    expect(() => assertLayoutIsolation(calls, workflow)).toThrow(/must initialize only its own layout hook/);
  });

  for (const target of workflow === 'graph' ? ['topology'] as const : ['topology', 'routes'] as const) {
    test(`gate rejects delayed ${target} initialization in the actual ${workflow} workflow`, async ({ page }) => {
      await mountActualRoot(page, workflow, target);
      await checkCumulative(page, workflow, 'initial mount before delayed subtree');
      if (target === 'topology') await openTopology(page);
      else await openRoutes(page);
      const calls = await readCalls(page);
      expect(calls).toEqual(Object.values(layoutNames).sort());
      expect(() => assertLayoutIsolation(calls, workflow)).toThrow(/must initialize only its own layout hook/);
      if (target === 'topology') await page.getByRole('button', { name: '拓扑检查', exact: true }).click();
      else await page.getByRole('button', { name: '地图', exact: true }).click();
      // A later unmount must not erase evidence of the forbidden initialization.
      expect(await readCalls(page)).toEqual(Object.values(layoutNames).sort());
    });
  }
}
