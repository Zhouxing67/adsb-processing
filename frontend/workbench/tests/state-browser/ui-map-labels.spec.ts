import { expect, test } from '@playwright/test';

test.use({ deviceScaleFactor: 2 });
test('dense map labels stay readable; current numbering tracks preview at real viewport scale', async ({ page }) => {
  await page.goto('/tests/state-browser/ui-map-labels.html');
  const calls = async () => JSON.parse((await page.getByTestId('drawn').textContent())!) as { text: string; x: number; y: number; font: string; color: string; background: string; box: number[] }[];
  await expect.poll(async () => (await calls()).some(call => call.text === '71')).toBe(true);
  const initial = await calls();
  const numbers = initial.filter(call => /^\d+$/.test(call.text));
  expect(numbers.length).toBeLessThan(80);
  const selected = numbers.find(call => call.text === '71')!;
  expect(selected.font).toContain('600 12px');
  expect(selected.font).toContain('Cascadia Mono');
  expect(selected.color).toBe('#1d5fa7');
  expect(selected.background).not.toBe('#334155');
  const gate = initial.find(call => call.text === 'GATE')!;
  expect(gate.font).toContain('Cascadia Mono');
  expect(gate.font).toContain('500 ');
  expect(gate.background).toBe('rgba(255, 255, 255, 0.95)');
  expect(gate.box[2]).toBeGreaterThan(0);
  for (let i = 0; i < numbers.length; i++) {
    const [x, y, width, height] = numbers[i].box;
    for (let j = 0; j < i; j++) {
      const [otherX, otherY, otherWidth, otherHeight] = numbers[j].box;
      expect(x < otherX + otherWidth && x + width > otherX && y < otherY + otherHeight && y + height > otherY).toBe(false);
    }
  }
  await expect(page.locator('canvas')).toHaveAttribute('width', '1280');
  await expect(page.locator('canvas')).toHaveCSS('pointer-events', 'none');
  await page.getByRole('button', { name: 'Numbers', exact: true }).click();
  await expect.poll(async () => (await calls()).filter(call => /^\d+$/.test(call.text)).map(call => call.text)).toEqual(['71']);
  await page.getByRole('button', { name: 'Preview', exact: true }).click();
  await expect.poll(async () => (await calls()).filter(call => /^\d+$/.test(call.text)).map(call => call.text)).toEqual(['1']);
  const beforePan = (await calls()).find(call => call.text === '1')!;
  await page.getByRole('button', { name: 'Pan', exact: true }).click();
  await expect.poll(async () => (await calls()).find(call => call.text === '1')!.x).not.toBe(beforePan.x);
  await page.getByRole('button', { name: 'Zoom', exact: true }).click();
  await expect.poll(async () => (await calls()).some(call => call.text === '1')).toBe(true);
});

test('Canvas text and WebGL color values share CSS selection and warning colors', async ({ page }) => {
  await page.goto('/tests/state-browser/ui-map-labels.html');
  await expect(page.getByTestId('palette')).toHaveText('{"selected":[29,95,167,255],"warning":[200,100,40,255]}');
  await page.evaluate(() => {
    document.documentElement.style.setProperty('--primary', '#884422');
    document.documentElement.style.setProperty('--accent-amber', 'rgb(10, 80, 120)');
  });
  await expect(page.getByTestId('palette')).toHaveText('{"selected":[136,68,34,255],"warning":[10,80,120,255]}');
  await expect.poll(async () => {
    const calls = JSON.parse((await page.getByTestId('drawn').textContent())!) as { text: string; color: string }[];
    return calls.find(call => call.text === '71')?.color;
  }).toBe('#884422');
});

test('stylesheet changes redraw map labels without camera interaction', async ({ page }) => {
  await page.goto('/tests/state-browser/ui-map-labels.html');
  const color = async (text: string) => {
    const calls = JSON.parse((await page.getByTestId('drawn').textContent())!) as { text: string; color: string; font: string }[];
    return calls.find(call => call.text === text);
  };
  await expect.poll(async () => (await color('71'))?.color).toBe('#1d5fa7');
  await page.evaluate(() => {
    const style = document.createElement('style'); style.id = 'theme-test';
    style.textContent = ':root { --primary: #884422; --map-number-size: 14px; --map-stand-text: #147a6e; --map-stand-weight: 500; }';
    document.head.append(style);
  });
  await expect.poll(async () => (await color('71'))?.color).toBe('#884422');
  expect((await color('71'))?.font).toContain('14px');
  await expect.poll(async () => (await color('GATE'))?.color).toBe('#147a6e');
  expect((await color('GATE'))?.font).toContain('500 ');
  await page.evaluate(() => { document.getElementById('theme-test')!.textContent = ':root { --primary: #147a6e; }'; });
  await expect.poll(async () => (await color('71'))?.color).toBe('#147a6e');
  await expect.poll(async () => (await color('GATE'))?.color).toBe('#334155');
  await page.evaluate(() => { document.getElementById('theme-test')!.remove(); });
  await expect.poll(async () => (await color('71'))?.color).toBe('#1d5fa7');
  // Direct CSSOM writes do not create DOM mutations; theme owners notify explicitly.
  await page.evaluate(async () => {
    const style = document.createElement('style'); document.head.append(style);
    // Let the DOM insertion notification settle before making a CSSOM-only edit.
    await new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())));
    style.sheet!.insertRule(':root { --primary: #884422; }');
    window.dispatchEvent(new Event('workbench:theme-change'));
  });
  await expect.poll(async () => (await color('71'))?.color).toBe('#884422');
});

test('camera frames reuse resolved styles and ignore unrelated head mutations', async ({ page }) => {
  await page.goto('/tests/state-browser/ui-map-labels.html');
  await expect(page.getByTestId('drawn')).toContainText('71');
  await page.evaluate(() => {
    const original = window.getComputedStyle;
    let reads = 0;
    window.getComputedStyle = (...args) => { if (args[0] === document.documentElement) reads++; return original(...args); };
    Object.defineProperty(window, 'mapStyleReads', { get: () => reads, configurable: true });
    const meta = document.createElement('meta'); meta.name = 'irrelevant-to-map-style'; document.head.append(meta);
  });
  await page.getByRole('button', { name: 'Pan', exact: true }).click();
  await page.getByRole('button', { name: 'Zoom', exact: true }).click();
  expect(await page.evaluate(() => Reflect.get(window, 'mapStyleReads'))).toBe(0);
});


test('stand backplates share number typography and retain every stand and its rotation', async ({ page }) => {
  await page.goto('/tests/state-browser/ui-map-labels.html');
  const expected = JSON.parse((await page.getByTestId('stand-angles').textContent())!) as { text: string; angle: number }[];
  expect(expected).toHaveLength(2);
  expect(expected.some(label => Math.abs(label.angle) > 1)).toBe(true);
  await page.getByRole('button', { name: 'Protect stands', exact: true }).click();
  for (const label of expected) {
    await expect.poll(async () => {
      const calls = JSON.parse((await page.getByTestId('drawn').textContent())!) as { text: string; angle: number }[];
      return calls.find(call => call.text === label.text)?.angle;
    }).toBeCloseTo(label.angle, 4);
  }
  await page.evaluate(() => document.documentElement.style.setProperty('--map-stand-background', '#eeeeff'));
  await expect.poll(async () => {
    const calls = JSON.parse((await page.getByTestId('drawn').textContent())!) as { text: string; background: string }[];
    return calls.filter(call => expected.some(label => label.text === call.text)).map(call => call.background);
  }).toEqual(['#eeeeff', '#eeeeff']);
});
