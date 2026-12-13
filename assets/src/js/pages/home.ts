import { mount } from 'svelte';
import RoleSummary from '@/js/components/RoleSummary.svelte';
import SubmissionQueue from '@/js/components/SubmissionQueue.svelte';

// The server renders the reader and their roles into the placeholder (home.html); the
// island turns them into a sentence. No placeholder means nobody is signed in.
const target = document.getElementById('role-summary');
if (target !== null) {
  const roles: unknown = JSON.parse(target.dataset.roles ?? '[]');
  mount(RoleSummary, {
    target,
    props: {
      uid: target.dataset.uid ?? '',
      roles: Array.isArray(roles) ? roles.filter((role): role is string => typeof role === 'string') : []
    }
  });
}

// The secretarial roles' queue of what the ICLA form received. The server renders the placeholder to them alone.
const queue = document.getElementById('submission-queue');
if (queue !== null) {
  // Coming back from a submission's page lands on the row that was opened there.
  const returning = document.referrer !== '' && new URL(document.referrer).pathname.startsWith('/submissions/');
  mount(SubmissionQueue, { target: queue, props: { returning } });
}
