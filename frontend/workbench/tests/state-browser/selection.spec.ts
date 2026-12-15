import { expect, test } from '@playwright/test';

for (const kind of ['route', 'flight'] as const) {
  test(`${kind} selection follows committed filters, preserves pagination and blocks unvalidated bulk submissions`, async ({ page }) => {
    let members = ['A1', 'A2', 'A3'];
    let fail = false;
    let release: (() => void) | undefined;
    let hold: Promise<void> | undefined;
    let validationStarted = 0;
    let submissions = 0;
    const selectionPath = kind === 'route' ? 'route-selection' : 'flight-selection';
    const listPath = kind === 'route' ? 'routes' : 'flights';
    const item = (key: string) => ({
      route_id: key, flight_key: key, flight_id: key, matches_current_graph: true,
      movement: 'departure', stand_ref: '009', runway_ref: '01', runway_interface_node: '3',
      status: 'candidate', note: null, flight_count: 0,
    });
    await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, graph_id: 'graph', revision: 1, stand_clusters: [] } }));
    await page.route('**/api/match-issues', route => route.fulfill({ json: { flight_keys: [], count: 0 } }));
    await page.route(`**/api/${selectionPath}?**`, async route => {
      validationStarted += 1;
      await hold;
      if (fail) return route.fulfill({ status: 503, json: {} });
      const keys = new URL(route.request().url()).searchParams.get('q') === 'B' ? ['B1', 'B2'] : members;
      return route.fulfill({ json: { [kind === 'route' ? 'route_ids' : 'flight_keys']: keys, count: keys.length } });
    });
    await page.route(`**/api/${listPath}?**`, route => {
      const params = new URL(route.request().url()).searchParams;
      const keys = params.get('q') === 'B' ? ['B1', 'B2'] : members;
      const currentPage = Number(params.get('page') || 1);
      return route.fulfill({ json: {
        items: keys.slice(currentPage === 2 ? 2 : 0, currentPage === 2 ? 3 : 2).map(item),
        total: keys.length, total_pages: 2, page: currentPage, page_size: 20,
        current_graph_id: 'graph', graph_id: 'graph', status_counts: {},
        dataset_max_points: 100, stand_options: [], runway_options: [], runway_interface_options: [],
      } });
    });
    await page.route(kind === 'route' ? '**/api/routes/batch-review' : '**/api/flights/stands/batch', route => {
      submissions += 1;
      const body = route.request().postDataJSON();
      expect(body[kind === 'route' ? 'route_ids' : 'flight_keys']).toEqual(['A2']);
      members = [];
      return route.fulfill({ json: { updated_count: 1, route_ids: ['A2'], status: 'verified', updated: 1, invalidated_keys: ['A2'] } });
    });
    await page.goto(`/tests/state-browser/harness.html?${selectionPath}`);
    const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
    const selected = page.getByTestId('selection');
    const ready = async () => {
      await expect(page.getByTestId('loaded')).toHaveText('true');
      await expect(page.getByTestId('blocked')).toHaveText('false');
    };
    await ready();
    await click('seed map');
    await click('select page');
    await expect(selected).toHaveText('A1,A2');
    await ready();
    await click('edit draft');
    await expect(selected).toHaveText('A1,A2');
    await click('page two');
    await expect(page.getByTestId('page')).toHaveText('2');
    await ready();
    await expect(selected).toHaveText('A1,A2');
    await click('sort');
    await ready();
    await click('page size');
    await ready();
    await expect(selected).toHaveText('A1,A2');
    if (kind === 'flight') await click('prepare match');
    await click('select all');
    await expect(selected).toHaveText('A1,A2,A3');
    if (kind === 'flight') {
      await click('deselect A1');
      await ready();
      await click('confirm match');
      await expect(page.getByTestId('submitted-match')).toHaveText('A2');
      await ready();
    }
    await click('apply draft');
    await expect(selected).toBeEmpty();
    await ready();
    await expect(page.getByTestId('map-count')).toHaveText('1');
    await click('select all');
    await expect(selected).toHaveText('B1,B2');
    await click('apply draft');
    await expect(selected).toHaveText('B1,B2');
    await click('reset filters');
    await expect(selected).toBeEmpty();
    await ready();
    await click('select all');
    await expect(selected).toHaveText('A1,A2,A3');
    await click('reset filters');
    await expect(selected).toHaveText('A1,A2,A3');
    await click('quick filter');
    await expect(selected).toBeEmpty();
    await ready();
    await click('select all');
    await expect(selected).toHaveText('A1,A2,A3');
    await click('quick filter');
    await expect(selected).toHaveText('A1,A2,A3');
    if (kind === 'route') {
      await click('same OD');
      await expect(selected).toBeEmpty();
      await ready();
      await click('select all');
      await expect(selected).toHaveText('A1,A2,A3');
      await click('same OD');
      await expect(selected).toHaveText('A1,A2,A3');
    }
    // A refresh starts validation; neither the button nor its handler may submit yet.
    hold = new Promise<void>(resolve => { release = resolve; });
    const before = validationStarted;
    await click('refresh');
    await expect.poll(() => validationStarted).toBeGreaterThan(before);
    await expect(page.getByRole('button', { name: 'bulk submit', exact: true })).toBeDisabled();
    await click('force bulk');
    expect(submissions).toBe(0);
    members = ['A2'];
    release!();
    hold = undefined;
    await expect(selected).toHaveText('A2');
    await ready();
    fail = true;
    await click('refresh');
    await expect(page.getByTestId('selection-error')).toContainText('选择校验失败');
    await expect(selected).toHaveText('A2');
    await expect(page.getByTestId('blocked')).toHaveText('true');
    await click('force bulk');
    expect(submissions).toBe(0);
    fail = false;
    await click('refresh');
    await ready();
    await expect(selected).toHaveText('A2');
    await click('bulk submit');
    await expect.poll(() => submissions).toBe(1);
    await expect(selected).toBeEmpty();
    await expect(page.getByTestId('map-count')).toHaveText('1');
  });
}
