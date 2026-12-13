import { expect, test } from './support/fixtures';

// An admin acting as a secretarial role on a dev instance (the e2e server is one: e2e/e2e-config.yaml). The
// rules of who may and what it grants are tests/test_assume_role.py's; what is asked here is that the control is
// on the page, that choosing changes what the admin can see, and that nobody else is offered it.

test('an admin acts as the Secretary to see the queue, and goes back to being an admin only', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/e2e/login/assume-admin?roles=admin');

  await expect(page.getByTestId('submission-queue')).toHaveCount(0);
  await expect(page.getByTestId('acting-as')).toHaveCount(0);
  await expect(page.getByText('Do not enter real personal data here')).toBeVisible();
  expect((await page.request.get('/api/submissions')).status()).toBe(403);
  await page.screenshot({ path: 'screenshots/assume-admin.png' });

  await page.getByLabel('Act as').selectOption('secretary');
  await page.getByRole('button', { name: 'Apply' }).click();

  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByTestId('acting-as')).toContainText('You are acting as Secretary');
  await expect(page.getByTestId('acting-as')).toContainText('Your own role is Admin');
  await expect(page.getByTestId('submission-queue')).toBeVisible();
  await expect(page.getByLabel('Act as')).toHaveValue('secretary');
  expect((await page.request.get('/api/submissions')).status()).toBe(200);
  await page.screenshot({ path: 'screenshots/assume-secretary.png' });

  await page.getByLabel('Act as').selectOption('');
  await page.getByRole('button', { name: 'Apply' }).click();

  await expect(page.getByTestId('acting-as')).toHaveCount(0);
  await expect(page.getByTestId('submission-queue')).toHaveCount(0);
  expect((await page.request.get('/api/submissions')).status()).toBe(403);
});

test('the choice stays on the page the admin was on', async ({ page }) => {
  await page.goto('/e2e/login/assume-stays?roles=admin');
  await page.goto('/documentation');

  await page.getByLabel('Act as').selectOption('assistant_secretary');
  await page.getByRole('button', { name: 'Apply' }).click();

  await expect(page).toHaveURL(/\/documentation$/);
  await expect(page.getByTestId('acting-as')).toContainText('Assistant Secretary');
});

test('somebody who is not an admin is not offered it and is refused if they ask', async ({ page }) => {
  await page.goto('/e2e/login/assume-secretary?roles=secretary');

  await expect(page.getByTestId('assume-role')).toHaveCount(0);
  expect((await page.request.post('/dev/assume', { form: { role: 'secretarial_team' } })).status()).toBe(403);
  await page.goto('/');
  await expect(page.getByTestId('role-summary')).toHaveText('Signed in as assume-secretary, with Secretary.');
});
