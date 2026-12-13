// The work queue's side of the server's routes (app/api/routes/submissions.py): what it asks, what it is told,
// and how a row says what the submission is.

export interface Submission {
  id: number;
  receivedAt: string;
  fullName: string;
  email: string;
  notifyProject: string;
  signing: string;
  /** What is known of the mail to the Secretary: `sent`, `sending` (on its way), or `not-sent`. */
  mail: string;
}

export interface Submissions {
  total: number;
  submissions: Submission[];
}

export interface SubmissionsApi {
  list: () => Promise<Response>;
}

export const submissionsApi: SubmissionsApi = {
  list: () => fetch('/api/submissions', { headers: { Accept: 'application/json' } })
};

const SIGNINGS: Record<string, string> = {
  typed: 'typed name',
  'signed-pdf': 'signed PDF',
  pgp: 'PGP signature'
};

/** How the submitter signed, in the words a row uses; a way this page does not know is shown as the server said it. */
export const signingWord = (signing: string): string => SIGNINGS[signing] ?? signing;

const WHEN = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  timeZone: 'UTC'
});

/** The moment a submission arrived, in UTC and said so: the Secretary works across time zones. */
export const receivedWhen = (iso: string): string => {
  const moment = new Date(iso);
  return Number.isNaN(moment.getTime()) ? iso : `${WHEN.format(moment)} UTC`;
};

/** The rows as the server answered them, or null when what came back is not that shape. */
export const parseSubmissions = (body: unknown): Submissions | null => {
  if (typeof body !== 'object' || body === null) return null;
  const { total, submissions } = body as { total?: unknown; submissions?: unknown };
  if (typeof total !== 'number' || !Array.isArray(submissions)) return null;
  return { total, submissions: submissions as Submission[] };
};

const REMEMBERED = 'sr-queue-last-opened';

/** The submission last opened from the queue, kept for the length of the tab, so coming back lands on it. */
export const remember = (id: number): void => {
  try {
    sessionStorage.setItem(REMEMBERED, String(id));
  } catch {
    // a browser that keeps nothing in the tab starts at the top again, which is all that is lost
  }
};

export const remembered = (): number | null => {
  try {
    const stored = sessionStorage.getItem(REMEMBERED);
    return stored === null ? null : Number(stored);
  } catch {
    return null;
  }
};
