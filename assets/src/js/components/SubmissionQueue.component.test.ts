import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';

import SubmissionQueue from '@/js/components/SubmissionQueue.svelte';
import type { Submission, SubmissionsApi } from '@/js/libs/submissions';

// The queue of ICLAs the form received. Which rows there are, in what order, and who may ask, is the server's
// (tests/test_submissions.py); what is asked here is that each answer of the server is said as itself: a
// reading that failed is not an empty queue, the one chip means the one thing, and the keyboard goes row to row.

const row = (id: number, changed: Partial<Submission> = {}): Submission => ({
  id,
  receivedAt: '2026-12-14T09:30:00+00:00',
  fullName: `Person ${id}`,
  email: `person${id}@example.org`,
  notifyProject: '',
  signing: 'typed',
  mail: 'sent',
  ...changed
});

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

const answering = (...answers: (Response | Error)[]) => {
  const list = vi.fn(async () => {
    const next = answers.length > 1 ? answers.shift() : answers[0];
    if (next instanceof Error) throw next;
    return next!.clone();
  });
  return { list } satisfies SubmissionsApi;
};

const queue = (rows: Submission[], total = rows.length) => json({ total, submissions: rows });
const rowsOnScreen = () => screen.queryAllByRole('link').filter((link) => link.hasAttribute('data-submission'));

afterEach(() => sessionStorage.clear());

describe('SubmissionQueue', () => {
  it('says it is reading until the server has answered', async () => {
    render(SubmissionQueue, { api: { list: () => new Promise(() => {}) } });

    expect((await screen.findByRole('status')).textContent).toContain('Reading the submissions');
    expect(rowsOnScreen()).toHaveLength(0);
  });

  it('lists the rows in the order the server gave, each a link to its page', async () => {
    render(SubmissionQueue, {
      api: answering(
        queue([
          row(7, { fullName: 'Ada Lovelace', email: 'ada@example.org', notifyProject: 'arbustum', signing: 'pgp' }),
          row(3, { fullName: 'Grace Hopper', signing: 'signed-pdf' })
        ])
      )
    });

    await waitFor(() => expect(rowsOnScreen()).toHaveLength(2));
    const [first, second] = rowsOnScreen();
    expect(first.getAttribute('href')).toBe('/submissions/7');
    expect(first.textContent).toContain('Ada Lovelace');
    expect(first.textContent).toContain('ada@example.org');
    expect(first.textContent).toContain('PGP signature, for arbustum');
    expect(first.textContent).toContain('14 Dec 2026, 09:30 UTC');
    expect(second.getAttribute('href')).toBe('/submissions/3');
    expect(second.textContent).toContain('signed PDF');
    expect(second.textContent).not.toContain(', for');
  });

  it('marks a submission whose mail is not sent, and only that one, with the chip the book gives it', async () => {
    render(SubmissionQueue, { api: answering(queue([row(2, { mail: 'not-sent' }), row(1)])) });

    await waitFor(() => expect(rowsOnScreen()).toHaveLength(2));
    const [unsent, sent] = rowsOnScreen();
    expect(unsent.querySelector('.bat-chip-awaiting')?.textContent).toContain('needs manual follow-up');
    expect(sent.querySelector('.bat-chip')).toBeNull();
  });

  it('gives no chip to a mail that is on its way: that is as it should be, and a chip would say it is not', async () => {
    render(SubmissionQueue, { api: answering(queue([row(2, { mail: 'sending' }), row(1)])) });

    await waitFor(() => expect(rowsOnScreen()).toHaveLength(2));
    expect(screen.queryByText('needs manual follow-up')).toBeNull();
  });

  it('shows what the submitter wrote as text, not as markup', async () => {
    render(SubmissionQueue, { api: answering(queue([row(1, { fullName: '<b>Ada</b>' })])) });

    await waitFor(() => expect(rowsOnScreen()).toHaveLength(1));
    expect(rowsOnScreen()[0].querySelector('b')).toBeNull();
    expect(rowsOnScreen()[0].textContent).toContain('<b>Ada</b>');
  });

  it('says that no ICLA has come in, and where one would come from, rather than showing nothing', async () => {
    render(SubmissionQueue, { api: answering(queue([])) });

    expect(await screen.findByText('No ICLA has come in through the form.')).toBeTruthy();
    expect(screen.getByRole('link', { name: '/icla' }).getAttribute('href')).toBe('/icla');
  });

  it('says how many there are where it shows only the newest', async () => {
    render(SubmissionQueue, { api: answering(queue([row(2), row(1)], 250)) });

    expect((await screen.findByTestId('queue-truncated')).textContent).toContain('The newest 2 of 250 are shown.');
  });

  describe('a reading that fails', () => {
    it.each([
      ['the server refuses', json({}, 403), 'the server said 403'],
      ['the server is down', json({}, 503), 'the server said 503'],
      ['the answer is not a list', json({ unexpected: true }), 'the answer was not a list'],
      ['nothing answers', new Error('network down'), 'network down']
    ])('is said as a failure, never as an empty queue, when %s', async (_name, answer, why) => {
      render(SubmissionQueue, { api: answering(answer) });

      const alert = await screen.findByRole('alert');
      expect(alert.textContent).toContain(`The submissions could not be read: ${why}`);
      expect(screen.queryByText('No ICLA has come in through the form.')).toBeNull();
    });

    it('is read again on request, and the list takes the place of the failure', async () => {
      const api = answering(json({}, 503), queue([row(5)]));
      render(SubmissionQueue, { api });

      await fireEvent.click(await screen.findByRole('button', { name: 'Try again' }));

      await waitFor(() => expect(rowsOnScreen()).toHaveLength(1));
      expect(screen.queryByRole('alert')).toBeNull();
      expect(api.list).toHaveBeenCalledTimes(2);
    });
  });

  describe('the keyboard', () => {
    const open = async () => {
      render(SubmissionQueue, { api: answering(queue([row(3), row(2), row(1)])) });
      await waitFor(() => expect(rowsOnScreen()).toHaveLength(3));
      return rowsOnScreen();
    };

    it('moves between the rows with the arrow keys, and stops at the ends', async () => {
      const rows = await open();
      rows[0].focus();

      await fireEvent.keyDown(rows[0], { key: 'ArrowDown' });
      expect(document.activeElement).toBe(rows[1]);
      await fireEvent.keyDown(rows[1], { key: 'ArrowDown' });
      await fireEvent.keyDown(rows[2], { key: 'ArrowDown' });
      expect(document.activeElement).toBe(rows[2]);
      await fireEvent.keyDown(rows[2], { key: 'ArrowUp' });
      expect(document.activeElement).toBe(rows[1]);
      await fireEvent.keyDown(rows[1], { key: 'Home' });
      expect(document.activeElement).toBe(rows[0]);
      await fireEvent.keyDown(rows[0], { key: 'ArrowUp' });
      expect(document.activeElement).toBe(rows[0]);
      await fireEvent.keyDown(rows[0], { key: 'End' });
      expect(document.activeElement).toBe(rows[2]);
    });

    it('leaves every other key to the page, and a key pressed away from the rows too', async () => {
      const rows = await open();
      rows[1].focus();

      const other = await fireEvent.keyDown(rows[1], { key: 'a' });
      expect(other).toBe(true);
      expect(document.activeElement).toBe(rows[1]);

      document.body.focus();
      await fireEvent.keyDown(screen.getByRole('list'), { key: 'ArrowDown' });
      expect(document.activeElement).not.toBe(rows[0]);
    });

    it('takes the arrow key from the page, so that it moves the row and not the scroll', async () => {
      const rows = await open();
      rows[0].focus();

      expect(await fireEvent.keyDown(rows[0], { key: 'ArrowDown' })).toBe(false);
    });
  });

  describe('coming back from a submission', () => {
    it('remembers the row that was opened', async () => {
      render(SubmissionQueue, { api: answering(queue([row(2), row(1)])) });
      await waitFor(() => expect(rowsOnScreen()).toHaveLength(2));
      rowsOnScreen()[1].addEventListener('click', (event) => event.preventDefault());

      await fireEvent.click(rowsOnScreen()[1]);

      expect(sessionStorage.getItem('sr-queue-last-opened')).toBe('1');
    });

    it('lands on that row when the reader returns', async () => {
      sessionStorage.setItem('sr-queue-last-opened', '2');
      render(SubmissionQueue, { api: answering(queue([row(3), row(2), row(1)])), returning: true });

      await waitFor(() => expect(document.activeElement?.getAttribute('data-submission')).toBe('2'));
    });

    it('does not take the focus of a reader who did not come back from a submission', async () => {
      sessionStorage.setItem('sr-queue-last-opened', '2');
      render(SubmissionQueue, { api: answering(queue([row(3), row(2), row(1)])), returning: false });

      await waitFor(() => expect(rowsOnScreen()).toHaveLength(3));
      expect(document.activeElement).toBe(document.body);
    });

    it('starts at the top when the row remembered is no longer there', async () => {
      sessionStorage.setItem('sr-queue-last-opened', '99');
      render(SubmissionQueue, { api: answering(queue([row(3), row(2)])), returning: true });

      await waitFor(() => expect(rowsOnScreen()).toHaveLength(2));
      expect(document.activeElement).toBe(document.body);
    });
  });
});
