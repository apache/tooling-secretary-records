import { afterEach, describe, expect, it, vi } from 'vitest';
import { parseSubmissions, receivedWhen, remember, remembered, signingWord } from '@/js/libs/submissions';

describe('signingWord', () => {
  it('says each way of signing in the words a row uses', () => {
    expect(['typed', 'signed-pdf', 'pgp'].map(signingWord)).toEqual(['typed name', 'signed PDF', 'PGP signature']);
  });

  it('shows a way it does not know as the server said it, rather than hiding the row', () => {
    expect(signingWord('carrier-pigeon')).toBe('carrier-pigeon');
  });
});

describe('receivedWhen', () => {
  it('says the moment in UTC, whatever zone the browser is in', () => {
    expect(receivedWhen('2026-12-14T09:30:00+00:00')).toBe('14 Dec 2026, 09:30 UTC');
    expect(receivedWhen('2026-12-14T23:30:00-05:00')).toBe('15 Dec 2026, 04:30 UTC');
  });

  it('gives back what it cannot read instead of saying a date that is not there', () => {
    expect(receivedWhen('last Tuesday')).toBe('last Tuesday');
  });
});

describe('parseSubmissions', () => {
  it('takes the shape the server answers', () => {
    expect(parseSubmissions({ total: 0, submissions: [] })).toEqual({ total: 0, submissions: [] });
  });

  it.each([null, 'text', 7, {}, { total: '3', submissions: [] }, { total: 3, submissions: 'none' }, { submissions: [] }])(
    'is null for %j, so that it is shown as a failed reading and not as an empty queue',
    (body) => {
      expect(parseSubmissions(body)).toBeNull();
    }
  );
});

describe('the submission remembered across navigation', () => {
  // the logic tests run without a browser, so the tab's storage is stood in for
  const storage = (denied = false) => {
    const kept = new Map<string, string>();
    const refuse = () => {
      throw new Error('denied');
    };
    return {
      getItem: denied ? refuse : (key: string) => kept.get(key) ?? null,
      setItem: denied ? refuse : (key: string, value: string) => void kept.set(key, value)
    };
  };

  afterEach(() => vi.unstubAllGlobals());

  it('is the last one opened', () => {
    vi.stubGlobal('sessionStorage', storage());
    expect(remembered()).toBeNull();
    remember(4);
    remember(9);

    expect(remembered()).toBe(9);
  });

  it('is nothing, and not an error, where the browser keeps nothing', () => {
    vi.stubGlobal('sessionStorage', storage(true));

    expect(() => remember(3)).not.toThrow();
    expect(remembered()).toBeNull();
  });
});
