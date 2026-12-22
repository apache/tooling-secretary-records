The Secretary and the Assistant Secretary can do everything in the queue. The
administration pages are for admins.

## ICLAs from the submission form

Somebody with no account can fill in and sign an ICLA at `/icla`, or follow an
invitation there. *ICLA form* in the sidebar goes to it, for everyone, signed in
or not. The form is open only once a mail relay is configured, or on an instance
in dev mode: without one, `/icla` says to send the ICLA by email, as before, and
the sidebar does not offer it. The submitter signs it one of three ways: by typing their full name and
agreeing to the terms, by signing the filled-in PDF and uploading it, or by
uploading the PDF with a detached PGP signature of it.

Each one is mailed to `secretary@apache.org` with the ICLA attached, as an
emailed ICLA arrives: replying goes to the submitter. A typed signature says,
in the mail, the name typed, when, and from which address. The mail comes from
`Secretary Records <donotreply@apache.org>`; no office title or team name signs it. Neither the PDF
signature nor the PGP signature is checked yet.

## The queue

Each submission is also kept, and the home page lists them: the newest first,
with when it arrived, the name and email of the submitter, how they signed, and
the project they asked to notify. Tab to a row: the up and down arrow keys move
from row to row, Home and End go to the first and the last, and Enter opens the
one you are on.

A row that says *needs manual follow-up* is a submission whose mail to the
Secretary is not recorded as sent, and none is on its way: the relay refused it,
or was not there, or, on an instance in dev mode, none is configured. Nobody has been told about it, so it is in
the queue and nowhere else. Open it, and work from the page. A row with no chip
is a submission whose mail went out, or is still going out: its page says so
while it is still going out.
If it has not gone after ten minutes, the row shows *needs manual follow-up*.
That can also be a mail that went out when the tool could not record it: check
the mailbox before you follow up. The queue shows what was true when the page
loaded, so reload it to see a mail that has failed since.

A row opens the page of that submission. It has everything the submitter wrote,
including the postal address, how and when they signed, and the files kept for
it. The ICLA, the signed ICLA and the PGP signature open in the browser. Only the
Secretary, the Assistant Secretary and the secretarial team can read the queue,
the page and the files. Admins cannot, except through *Act as* on a dev
instance (*Admin*, below).

The queue only has what came through the form. Email that arrives at
`secretary@apache.org` is not in it yet, and nothing in the queue files an ICLA
yet: the mail is what you work from.
