import { expect, test } from './support/fixtures';

// The admin's data browser shows how the ICLA form is doing and nothing of who wrote to it
// (tests/test_admin_data.py has the rule for each column).

test('an admin sees that a submission arrived and none of what the submitter wrote', async ({ page }) => {
  const name = `Browser Tester ${Date.now()}`;
  const sent = await page.request.post('/icla/submit', {
    multipart: {
      fields: JSON.stringify({
        full_name: name,
        family_first: false,
        public_name: '',
        postal_address: '77 Browser Lane\nTestville',
        country: 'Exampleland',
        email: 'browser-tester@example.org',
        apache_ids: ['btester'],
        notify_project: 'Browser Tester, browser-tester@example.org',
        invitation: ''
      }),
      signing: 'typed',
      typedSignature: name,
      agreed: 'true'
    }
  });
  expect(sent.status(), await sent.text()).toBe(201);

  await page.goto('/e2e/login/browser-admin?roles=admin');
  await page.getByRole('link', { name: 'Data browser' }).click();

  await expect(page.getByTestId('no-tables')).toHaveCount(0);
  await expect(page.getByRole('navigation', { name: 'Tables' }).getByRole('link', { name: 'iclasubmission' })).toBeVisible();
  const headers = await page.getByRole('columnheader').allTextContents();
  expect(headers).toEqual(['id', 'received_at', 'signing', 'mailed', 'sending']);
  await expect(page.getByRole('cell', { name: 'typed' }).first()).toBeVisible();
  for (const personal of [name, '77 Browser Lane', 'browser-tester@example.org', 'btester']) {
    await expect(page.getByText(personal)).toHaveCount(0);
  }
  await page.screenshot({ path: 'screenshots/data-browser.png', fullPage: true });
});
