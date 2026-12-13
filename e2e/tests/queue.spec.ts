import type { APIRequestContext } from '@playwright/test';
import { expect, test } from './support/fixtures';

// The secretarial roles' queue of what the ICLA form received, and the page of one submission. The harness has
// no mail relay, so every submission here is kept and not mailed, and carries the chip that says so
// (tests/test_submissions.py has the rules of who may read what).

// The server is shared by the whole run, and a kept one by several: each test writes under a name of its own.
const unique = (name: string) => `${name} ${Date.now()}${Math.floor(Math.random() * 1000)}`;

const submit = async (request: APIRequestContext, name: string) => {
  const response = await request.post('/icla/submit', {
    multipart: {
      fields: JSON.stringify({
        full_name: name,
        family_first: false,
        public_name: '',
        postal_address: '12 St James Square\nLondon',
        country: 'United Kingdom',
        email: 'queue@example.org',
        apache_ids: ['queue'],
        notify_project: '',
        invitation: ''
      }),
      signing: 'typed',
      typedSignature: name,
      agreed: 'true'
    }
  });
  expect(response.status(), await response.text()).toBe(201);
};

test('a submission the form kept is in the queue, opens as a page, and the reader is brought back to its row', async ({
  page
}) => {
  const name = unique('Queue Tester');
  await submit(page.request, name);

  await page.goto('/e2e/login/queue-secretary?roles=secretary');
  const row = page.getByRole('link', { name: new RegExp(name) });
  await expect(row).toBeVisible();
  // the harness has no relay: said on the row, with the words the book gives it
  await expect(row.getByText('needs manual follow-up')).toBeVisible();
  await expect(row).toContainText('typed name');
  await page.screenshot({ path: 'screenshots/queue-desktop.png', fullPage: true });

  await row.click();
  await expect(page).toHaveURL(/\/submissions\/\d+$/);
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(`ICLA from ${name}`);
  await expect(page.getByText('12 St James Square')).toBeVisible();
  await expect(page.getByTestId('not-mailed')).toContainText('The mail to the Secretary is not recorded as sent');
  await page.screenshot({ path: 'screenshots/submission.png', fullPage: true });

  // the kept PDF opens in the browser, from the session of the reader and from nobody else
  const file = page.getByRole('link', { name: 'The ICLA, filled in' });
  const opened = await page.request.get((await file.getAttribute('href')) ?? '');
  expect(opened.status()).toBe(200);
  expect(opened.headers()['content-type']).toBe('application/pdf');
  expect(opened.headers()['content-disposition'] ?? '').not.toContain('attachment');

  await page.getByRole('link', { name: 'The queue' }).click();
  await expect(page.getByRole('link', { name: new RegExp(name) })).toBeFocused();
});

test('the arrow keys move from row to row', async ({ page }) => {
  const first = unique('Arrow First');
  const second = unique('Arrow Second');
  await submit(page.request, first);
  await submit(page.request, second);

  await page.goto('/e2e/login/queue-keyboard?roles=secretary');
  // newest first: the second to arrive is the row above
  const above = page.getByRole('link', { name: new RegExp(second) });
  const below = page.getByRole('link', { name: new RegExp(first) });
  await above.focus();

  await page.keyboard.press('ArrowDown');
  await expect(below).toBeFocused();
  await page.keyboard.press('ArrowUp');
  await expect(above).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/submissions\/\d+$/);
});

test('on a phone a row keeps its chip, with the word clipped and still its name', async ({ page }) => {
  const name = unique('Phone Tester');
  await submit(page.request, name);
  await page.setViewportSize({ width: 390, height: 844 });

  await page.goto('/e2e/login/queue-phone?roles=secretary');
  const row = page.getByRole('link', { name: new RegExp(name) });
  await expect(row).toBeVisible();
  await expect(row.locator('.bat-chip-awaiting')).toBeVisible();
  // the word is clipped to nothing visible, and stays in the row's name for a screen reader
  await expect(row.locator('.bat-chip-word')).toHaveCSS('clip-path', 'inset(50%)');
  await expect(row).toHaveAccessibleName(/needs manual follow-up/);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: 'screenshots/queue-phone.png' });
});

test('an admin and somebody with no role cannot read a submission', async ({ page }) => {
  const name = unique('Private Person');
  await submit(page.request, name);

  for (const login of ['queue-admin?roles=admin', 'queue-nobody']) {
    await page.goto(`/e2e/login/${login}`);
    await expect(page.getByTestId('submission-queue')).toHaveCount(0);
    expect((await page.request.get('/api/submissions')).status()).toBe(403);
    expect((await page.request.get('/submissions/1')).status()).toBe(403);
    expect((await page.request.get('/submissions/1/files/0')).status()).toBe(403);
    await expect(page.getByText(name)).toHaveCount(0);
  }
});
