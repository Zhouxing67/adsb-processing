import { expect, test } from '@playwright/test';

test('stand editing focuses search on open and on return from recommendations', async ({ page }) => {
  await page.route('**/api/flights/**', route => route.fulfill({ json: { high: [] } }));
  await page.goto('/tests/state-browser/editing-focus.html');
  const trigger = page.locator('.stand-edit-trigger');
  await trigger.click();
  const search = page.getByRole('searchbox', { name: '搜索可选机位' });
  await expect(search).toBeFocused();
  await page.getByRole('button', { name: '推荐机位', exact: true }).click();
  await page.getByRole('button', { name: '返回机位搜索' }).click();
  await expect(search).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(trigger).toBeFocused();
});

test('renaming selects the existing name and IME Enter never submits edits', async ({ page }) => {
  await page.goto('/tests/state-browser/editing-focus.html');
  await page.getByRole('button', { name: '重命名机位组 #1' }).click();
  const rename = page.getByRole('textbox', { name: '编辑机位组 #1 名称' });
  await expect(rename).toBeFocused();
  expect(await rename.evaluate(input => (input as HTMLInputElement).selectionEnd! - (input as HTMLInputElement).selectionStart!)).toBe('原名称'.length);
  await rename.fill('新名称');
  await rename.dispatchEvent('keydown', { key: 'Enter', isComposing: true });
  await expect(page.getByTestId('renames')).toHaveText('0');
  await rename.dispatchEvent('keydown', { key: 'Enter', keyCode: 229 });
  await expect(page.getByTestId('renames')).toHaveText('0');
  await rename.press('Enter');
  await expect(page.getByTestId('renames')).toHaveText('1');
  await rename.press('Escape');
  await page.getByRole('button', { name: '编辑路径 R1 备注' }).click();
  const note = page.getByPlaceholder('备注', { exact: true });
  await expect(note).toBeFocused();
  await note.fill('新备注');
  await note.dispatchEvent('keydown', { key: 'Enter', isComposing: true });
  await expect(page.getByTestId('notes')).toHaveText('0');
  await expect(note).toBeVisible();
  await note.press('Enter');
  await expect(page.getByTestId('notes')).toHaveText('1');
});
