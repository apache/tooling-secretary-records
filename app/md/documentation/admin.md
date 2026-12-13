Admins (the Tooling PMC, and infra root) look after the instance. They do not read the queue.

## Data browser

*Data browser*, in the sidebar under *Administration*, lists the tables an admin
may see, and only their columns that hold no personal data. For the ICLA
submissions that is when each arrived, how it was signed, whether its mail went
out, and whether a send was started and not finished, newest first. It shows
nothing a submitter wrote, typed or signed, and no admin reads those.

## Server status

*Server status*, below it in the sidebar, says when the instance started, whether
it is in dev mode, which database it runs on and which migration it is at,
whether outgoing mail is configured, and who holds each of the three secretarial
roles.

## Acting as a role, on a dev instance

On an instance in dev mode, which says so in a banner on every page, *Act as* in
that banner lets an admin see what the Secretary, the Assistant Secretary or the
secretarial team sees. Choose a role and *Apply*; choose *Admin only* to stop.
The choice is kept on your session alone, and you stay an admin: you are acting as
the other role besides, and the banner says so.

It exists only where there is no production data, so that an admin can test the
queue without being the Secretary. Do not enter real personal data on such an
instance: whoever acts as the Secretary can read it. On an instance that is not in
dev mode there is no *Act as*, and an admin does not read the queue.
