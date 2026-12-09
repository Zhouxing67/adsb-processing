import { expect, test } from '@playwright/test';

for (const kind of ['flight', 'route'] as const) {
  test(`${kind} remembers committed preferences per graph, resets reload pages and preserves remount pages`, async ({ page }) => {
    let graph = 'graph-A';
    await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, graph_id: graph, stand_clusters: [], revision: 1 } }));
    await page.route('**/api/match-issues', route => route.fulfill({ json: { flight_keys: [], count: 0 } }));
    const listPath = kind === 'route' ? 'routes' : 'flights';
    await page.route(`**/api/${listPath}?**`, route => {
      const params = new URL(route.request().url()).searchParams;
      return route.fulfill({ json: { items: [], total: 100, total_pages: 5,
        page: Number(params.get('page')), current_graph_id: graph, graph_id: graph,
        status_counts: {}, dataset_max_points: 100, stand_options: [], runway_options: [], runway_interface_options: [],
      } });
    });
    await page.goto(`/tests/state-browser/harness.html?${kind}-selection`);
    await expect(page.getByTestId('loaded')).toHaveText('true');
    const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
    await click('edit draft');
    await click('apply draft');
    await click('sort');
    await click('page size');
    await click('page two');
    await expect(page.getByTestId('page')).toHaveText('2');
    await click('toggle table');
    await click('toggle table');
    await expect(page.getByTestId('page')).toHaveText('2');
    await page.reload();
    await expect(page.getByTestId('loaded')).toHaveText('true');
    await expect(page.getByTestId('page')).toHaveText('1');
    await expect(page.getByTestId('filter-query')).toHaveText('B');
    await expect(page.getByTestId('page-size')).toHaveText('50');
    await expect(page.getByTestId('sort-by')).toHaveText(kind === 'flight' ? 'point_count' : 'flight_count');
    await expect(page.getByTestId('selection')).toBeEmpty();
    graph = 'graph-B';
    await page.reload();
    await expect(page.getByTestId('loaded')).toHaveText('true');
    await expect(page.getByTestId('filter-query')).toBeEmpty();
    await expect(page.getByTestId('page-size')).toHaveText('20');
    await expect(page.getByTestId('sort-by')).toBeEmpty();
    await click('edit draft');
    await page.reload();
    await expect(page.getByTestId('loaded')).toHaveText('true');
    await expect(page.getByTestId('filter-query')).toBeEmpty();
    graph = 'graph-A';
    await page.reload();
    await expect(page.getByTestId('filter-query')).toHaveText('B');
    await expect(page.getByTestId('page-size')).toHaveText('50');
  });
}
