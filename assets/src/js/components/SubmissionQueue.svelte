<script lang="ts">
  import { onMount, tick } from 'svelte';
  import {
    parseSubmissions,
    receivedWhen,
    remember,
    remembered,
    signingWord,
    submissionsApi,
    type Submissions,
    type SubmissionsApi
  } from '@/js/libs/submissions';

  type Props = {
    api?: SubmissionsApi;
    /** Whether the reader came from a submission's page, which is when the row they opened is found again. */
    returning?: boolean;
  };

  let { api = submissionsApi, returning = false }: Props = $props();

  type Reading = { state: 'loading' } | { state: 'failed'; why: string } | { state: 'read'; found: Submissions };

  let reading: Reading = $state({ state: 'loading' });
  let list: HTMLElement | undefined = $state();

  // One reading at a time: "Try again" is offered only once the last one has failed.
  const read = async () => {
    reading = { state: 'loading' };
    let next: Reading;
    try {
      const response = await api.list();
      const found = response.ok ? parseSubmissions(await response.json()) : null;
      next =
        found !== null
          ? { state: 'read', found }
          : { state: 'failed', why: response.ok ? 'the answer was not a list' : `the server said ${response.status}` };
    } catch (error) {
      next = { state: 'failed', why: error instanceof Error ? error.message : String(error) };
    }
    reading = next;
    if (next.state === 'read' && returning) await findAgain(next.found);
  };

  const findAgain = async (found: Submissions) => {
    const id = remembered();
    if (id === null || !found.submissions.some((s) => s.id === id)) return;
    await tick();
    const row = list?.querySelector<HTMLElement>(`[data-submission="${id}"]`);
    row?.focus();
    row?.scrollIntoView({ block: 'nearest' });
  };

  onMount(read);

  // Arrow keys move between the rows and Enter opens the one focused, which is what a link does anyway.
  const onkeydown = (event: KeyboardEvent) => {
    const rows = Array.from(list?.querySelectorAll<HTMLElement>('a[data-submission]') ?? []);
    const at = rows.indexOf(document.activeElement as HTMLElement);
    const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: rows.length - 1 }[event.key];
    if (to === undefined || rows.length === 0 || at === -1) return;
    event.preventDefault();
    // past either end there is no row, and nothing moves
    rows[to]?.focus();
  };
</script>

<section aria-labelledby="submission-queue-heading" data-testid="submission-queue">
  <h2 class="h5 mb-3" id="submission-queue-heading">ICLAs from the form</h2>

  {#if reading.state === 'loading'}
    <p role="status" class="text-muted">Reading the submissions...</p>
  {:else if reading.state === 'failed'}
    <div class="alert alert-danger d-flex flex-wrap align-items-center gap-3" role="alert">
      <span>The submissions could not be read: {reading.why}.</span>
      <button type="button" class="btn btn-outline-secondary btn-sm" onclick={read}>Try again</button>
    </div>
  {:else if reading.found.submissions.length === 0}
    <div class="bat-empty">
      <b>No ICLA has come in through the form.</b>
      When somebody sends one at
      <a href="/icla">/icla</a>
      , it appears here.
    </div>
  {:else}
    <div class="card">
      <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
      <ul class="list-unstyled mb-0" aria-label="ICLAs from the form, newest first" bind:this={list} {onkeydown}>
        {#each reading.found.submissions as submission (submission.id)}
          <li>
            <a
              class="bat-row"
              href="/submissions/{submission.id}"
              data-submission={submission.id}
              onclick={() => remember(submission.id)}>
              <span class="bat-row-lead text-muted">{receivedWhen(submission.receivedAt)}</span>
              <span>
                <span class="bat-row-subject">{submission.fullName}</span>
                <span class="text-muted">{submission.email}</span>
              </span>
              <span class="text-muted">
                {signingWord(submission.signing)}{submission.notifyProject === ''
                  ? ''
                  : `, for ${submission.notifyProject}`}
              </span>
              <span class="bat-row-end">
                {#if submission.mail === 'not-sent'}
                  <span
                    class="bat-chip bat-chip-awaiting"
                    title="The mail to the Secretary is not recorded as sent, and none is on its way">
                    <i class="bi bi-person-exclamation" aria-hidden="true"></i>
                    <span class="bat-chip-word">needs manual follow-up</span>
                  </span>
                {/if}
              </span>
            </a>
          </li>
        {/each}
      </ul>
    </div>
    {#if reading.found.total > reading.found.submissions.length}
      <p class="text-muted mt-2" data-testid="queue-truncated">
        The newest {reading.found.submissions.length} of {reading.found.total} are shown.
      </p>
    {/if}
  {/if}
</section>
