import { chooseMapSource } from './map-source';
import { expect, test } from '@playwright/test';

test('stand edits retain the updated excluded row without selection and refresh all route support counts', async ({ page }) => {
  let stand = '009';
  let count = 1;
  let externalRefresh = false;
  const flight = (key: string) => ({
    flight_key: key, flight_id: key, flight_number: key, movement_type: 'departure',
    stand_position: key === 'A' ? stand : '009', effective_stand: key === 'A' ? stand : '009',
    runway: '01', start_time: '2024-01-01T00:00:00Z', end_time: '2024-01-01T00:01:00Z',
    source: 'test', inconsistent_fields: [], point_count: 20, effective_point_count: 20,
    is_issue: false, od_candidates: [], match: { status: key === 'A' && stand !== '009' ? 'unmatched' : 'success', diagnostics: null },
  });
  const routeItem = () => ({ route_id: 'R', flight_count: count, status: 'verified', total_length_m: 100 });
  await page.addInitScript(() => localStorage.setItem('airport-workbench:table:v1:flights:graph', JSON.stringify({ filters: { stands: ['009'] } })));
  await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, graph_id: 'graph', revision: 1, stand_clusters: [], edges: { type: 'FeatureCollection', features: [{ type: 'Feature', properties: { aeroway: 'parking_position', ref: '010' }, geometry: { type: 'LineString', coordinates: [] } }] } } }));
  await page.route('**/api/match-issues', route => route.fulfill({ json: { flight_keys: [], count: 0 } }));
  await page.route('**/api/flights?**', route => {
    if (new URL(route.request().url()).searchParams.has('route_id')) return route.fulfill({ json: { items: [], total: count, page: 1, page_size: 20, total_pages: count ? 1 : 0 } });
    return route.fulfill({ json: {
    items: (stand === '009' && !externalRefresh ? ['A', 'B'] : ['B', 'C']).map(flight),
    total: 2, total_pages: 1, page: 1, page_size: 20, graph_id: 'graph',
    stand_options: ['009', '010'], graph_stand_options: ['009', '010'], runway_options: ['01'], dataset_max_points: 100,
  } });
  });
  await page.route('**/api/flight-selection?**', route => route.fulfill({ json: { flight_keys: stand === '009' ? ['A', 'B'] : ['B', 'C'], count: 2 } }));
  await page.route('**/api/flights/A?**', route => route.fulfill({ json: { summary: flight('A'), match: flight('A').match } }));
  await page.route('**/api/flights/*/geometry', route => {
    const key = new URL(route.request().url()).pathname.split('/')[3];
    return route.fulfill({ json: { flight_key: key, flight_id: key, flight: { type: 'FeatureCollection', features: [] }, path: null, match: flight(key).match } });
  });
  await page.route('**/api/flights/A/stand', route => {
    stand = route.request().postDataJSON().stand_position;
    count = stand === '009' ? 1 : 0;
    return route.fulfill({ status: 204 });
  });
  await page.route('**/api/routes?**', route => route.fulfill({ json: { items: [routeItem()], total: 1 } }));
  await page.route('**/api/routes/R/geometry', route => route.fulfill({ json: { route: routeItem(), path: { type: 'FeatureCollection', features: [] } } }));
  await page.goto('/tests/state-browser/harness.html?retained');
  const row = () => page.getByRole('row').filter({ has: page.getByRole('button', { name: 'A', exact: true }) });
  const counts = async (value: string) => {
    for (const key of ['map-support', 'panel-support', 'list-support']) await expect(page.getByTestId(key)).toHaveText(value);
  };
  await counts('1');
  await chooseMapSource(page, '航班', '表格投影');
  await expect(page.getByTestId('retained-inspection-key')).toHaveText('A');
  externalRefresh = true;
  await page.getByRole('button', { name: '刷新航班列表', exact: true }).click();
  await expect(row()).toContainText('暂留');
  await expect(page.getByTestId('retained-inspection-key')).toHaveText('A');
  externalRefresh = false;
  await page.getByRole('button', { name: '刷新航班列表', exact: true }).click();
  await expect(row()).not.toContainText('暂留');
  await row().getByRole('checkbox').check();
  const edit = async (value: string) => {
    await row().getByRole('button', { name: stand, exact: true }).click();
    await page.getByRole('radio', { name: value, exact: true }).click();
    await page.getByRole('button', { name: '保存', exact: true }).click();
  };
  await expect(page.getByTestId('retained-focus-seq')).toHaveText('1');
  await page.getByTestId('retained-inspection-rail').getByRole('button', { name: '修改 A 机位' }).click();
  await page.getByRole('radio', { name: '010', exact: true }).click();
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByTestId('retained-focus-seq')).toHaveText('1');
  await expect(row()).toContainText('暂留');
  await expect(row()).toContainText('010');
  await expect(row()).toContainText('未匹配');
  await expect(page.getByTestId('retained-inspection-key')).toHaveText('A');
  await expect(page.getByTestId('retained-inspection-rail').locator('[data-flight-key="A"]')).toHaveAttribute('data-current', 'true');
  await expect(row().getByRole('checkbox')).toBeDisabled();
  await expect(row().getByRole('checkbox')).not.toBeChecked();
  await expect(row().getByRole('button', { name: '匹配', exact: true })).toBeEnabled();
  await expect(page.getByRole('row').nth(1)).toContainText('A');
  await counts('0');
  await page.getByRole('checkbox', { name: '选择本页航班', exact: true }).check();
  await expect(page.getByText('已选 2 条', { exact: true })).toBeVisible();
  await expect(row().getByRole('checkbox')).not.toBeChecked();
  // Editing back restores ordinary membership and checkbox behavior.
  await edit('009');
  await expect(row()).not.toContainText('暂留');
  await expect(row().getByRole('checkbox')).toBeEnabled();
  await counts('1');
  await edit('010');
  await expect(row()).toContainText('暂留');
  await page.getByRole('button', { name: '刷新航班列表', exact: true }).click();
  await expect(row()).toHaveCount(1);
  await page.getByRole('button', { name: '清除暂留', exact: true }).click();
  await expect(row()).toHaveCount(0);
});
