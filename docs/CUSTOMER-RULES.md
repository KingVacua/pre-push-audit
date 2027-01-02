# Customer scan rules

Date: 2026-12-17

This page lists every rule the workflow report uses. Each finding shows its
level, file, line, plain reason, and what to do.

## Levels

- **High**: a real security risk. Code or a token can do more than it should.
- **Medium**: a real gap. It can depend on repository settings or surprise you.
- **Low**: advice. It is a style choice, not a security problem.

## High

### 1. Action must use a full commit ID

Every `uses:` line for an action from another repository must use a full
40-character commit ID. A branch or tag such as `@v4` or `@main` can move, so
the code that runs can change without a change in your repository.

What passes: a full 40-character commit ID; a local path starting with `./` or
`$/` (both run the commit that is already running); a `docker://` image
reference; and an expression reference.

What fails: an action with no version, or an action pinned to a tag or branch.

### 2. No write permission at the top of a workflow

A top-level `permissions:` entry set to `write`, or `permissions: write-all`,
gives that write access to every job in the workflow. Put write access only on
the job that needs it.

## Medium

### 3. Permission block is missing

A workflow must declare permissions at the top or on every job. This rule
fails when there is no top-level permission block and at least one job has no
permission block. Those jobs get the repository default token scope.

A workflow passes when every job declares its own permissions, even without a
top-level block. A reusable workflow with no permission block gets advice at
the Low level instead; see rule 9.

### 4. Schedule uses a range with a step

A schedule entry with a field such as `9-54/15` uses a range with a step.
GitHub may stop running it. List each time explicitly, or use a step with `*`
such as `*/6`.

### 5. Workflow state is unknown or parked

The state comes from a top comment line that starts with `# State:`.

- A value other than `live`, `gated` or `parked`, or more than one State line,
  is Medium: **Workflow state is unknown**.
- `# State: parked` is Medium: **Workflow is parked**.
- `# State: gated` without a `# Gate:` line that names a switch or secret is
  Medium: **Gated workflow has no switch named**.
- `# State: live` with no trigger other than `workflow_dispatch` is Medium:
  **Workflow is marked live but only starts by hand**.

Any other problem with the State line or its backup line is Medium: **Workflow
state needs attention**.

## Low (advice)

### 6. Top permission block is not empty (advice)

The top permission block has permissions, but no write scope. For example,
`contents: read` gives read access to every job. Read-only permissions at the
top are a common and safe style choice. For tighter limits, start with
`permissions: {}` and give each job only the permissions it needs. A write
scope at the top is High under rule 2.

### 7. Missing Purpose line (advice)

The workflow has no top comment line starting with `# Purpose:`. This is a
style convention, not a security problem.

### 8. Missing State line (advice)

The workflow has no top comment line starting with `# State:`. This is a style
convention, not a security problem.

### 9. Reusable workflow has no permission block (advice)

A workflow whose only trigger is `workflow_call` is called by another
workflow. It gets the permissions of the job that calls it, or the repository
default if the caller sets none. Declaring only the permissions it needs at
the top or on each job keeps the limit clear.

## Monthly report and payment

Each new monthly report has a plain `Payment:` line. It says
`Payment: $19.77 due for <YYYY-MM>.` using `MONTHLY_PRICE`, or
`Payment: paid for <YYYY-MM>.` when the ledger shows that month already paid.
The due line puts the PayPal and Cash App links from `PAYMENT_LINKS` next to
the charge. A month covered by a `cancel.json` stop month gets no new report.
There is no card data.

Next to each new report, the script writes a mail body at
`customers/<owner>-<repo>/reports/<YYYY-MM>-mail.txt`. Its header says
`Status: ready to send. Not sent.` The message has a short subject, the month,
the due or paid amount with the PayPal and Cash App links from `PAYMENT_LINKS`
when a payment is due, `The report is attached.`, and the cancel line
`To cancel, reply to this email before the 1st of next month.` It has no
internal names, file paths, workflow names or tokens.

The workflow does not send mail and does not take money. Step for Jermont:
copy the body, attach the report, send. The mail body is ready to send, not
sent.

Existing reports are not rewritten. Only new monthly reports get the Payment
line and the mail body.

## Files that cannot be read

A file that cannot be read is named in the report. It is not counted as a
finding, and the scan continues with the other files.

## What the scan does not do

The scan reads public workflow files only. It needs no token, never writes to
the scanned repository, and does not inspect action code, branch protection,
or repository settings.
