# nhctl commands

What the commands of nhctl do, and why nhctl rejects some of them. To install it, follow [install.md](install.md). `nhctl <group> <command> --help` lists all options.

nhctl reads and writes issues, comments and labels as the GitHub App of your instance. When a command needs that, it makes an installation token from the App key in the
macOS Keychain and keeps it in memory only. The board is written with the `gh` login of the owner.

In the examples, `app` is the key of a project and `inbox` is the name of the issue repository.

- Agents write to the issue repository only with nhctl, never with `gh`. For all other repositories they go on using `gh`.
- Decisions are made by the owner, the person who answers the questions. When the owner explicitly decides or approves something, the agent does as it was told. If that answers a Decision or an Approval in the
  issue repository, the agent records it with `nhctl decision relay` and quotes the owner's words. No agent settles a decision without
  the owner's instruction.

| Exit code | Meaning |
| --- | --- |
| 0 | done, also when there was nothing to change |
| 1 | failed while running, for example: no connection, a wrong setting, an issue that does not exist |
| 2 | the command was not given correctly: an unknown or missing option, a value of the wrong form or not among the choices, an unknown key for `config get` |
| 3 | refused, because the rules do not allow it. Nothing was written |

## Agent ID

- Give it with `--agent <Agent ID>`. Without that option nhctl takes the agent whose workspace (`orca.workspaces` in `registry/projects.yaml`) contains the working
  directory. `nhctl whoami` shows it. The other commands that only read do not need one.
- When a command needs an Agent ID and there is no agent for the working directory, or more than one, nhctl refuses and asks for `--agent`. In a workspace, `--agent` accepts only
  an agent of that workspace. Bots without a workspace, such as the operator bot, use `--agent` outside of the workspaces.
- An agent can do only what its `permissions` in `registry/agents.yaml` allow. Project agents write only to issues of their own project.
  nhctl refuses an issue with the label of another project. It does not refuse one that has no project label, or a label that is not in the Registry. Find out first to which project
  such an issue belongs.
- When the ID of an agent changes, keep the old one in `aliases`. It still works, and a message on stderr names the current ID. Headers and
  records in closed issues that have the old ID stay valid.

## Issue numbers

An issue is written `<repository name>#<number>`, for example `inbox#42`. nhctl uses this form in the headers of its texts and in lists of related issues. In its other messages, a number
alone, such as `#42`, is an issue of the issue repository.

- Where a command takes a number, `42`, `inbox#42` and `alice/inbox#42` all work. `'#42'` works too, but only in quotes: in many shells an unquoted `#` starts a comment. With the name of another repository, nhctl refuses before it asks GitHub, even
  if an issue with that number exists here (exit code 1).
- A `#42` without a name in a body or comment means an issue of the issue repository. If you transferred issues from another repository and the old
  numbers could be mistaken for new ones, set `link_bare_numbers` to `false`. Then nhctl counts only numbers with a name as relations and mentions. GitHub still shows a bare `#42` as a link.
- Options that take the ID of a comment (`--reply-to`, `--comment`, `--replaces`) accept digits only.

## Everyday commands

In the examples of this page, `#` begins an explanation. An interactive zsh, the default shell of macOS, takes it for a part of the command. Leave it out when you copy a line, or
run `setopt interactivecomments` first.

```bash
nhctl whoami

# File an issue. It gets the labels type, project, status:open and priority, and blocking with --blocking.
# The template has the text sections of the issue form. Project, priority, Blocking and the receiving agent are options of `issue create`.
nhctl issue template --type decision > body.md
# Now fill in body.md. nhctl does not notice sections that are still empty.
nhctl issue create --type decision --project app --priority P1 --blocking \
  --title "Do we add a repository layer?" --body-file body.md

# Read. Without the relations it is faster, because the other issues are not read.
nhctl issue show 42 [--json] [--no-comments] [--no-relations]
nhctl issue list [--state open|closed|all] [--status needs-human] [--type decision] [--project app] [--limit 50] [--json]   # --limit 0 shows all

# Comment. With --to it is a request to that agent and gets a request ID.
nhctl issue comment 42 --body "Let us split off only the areas with complex queries." [--reply-to <comment ID>] [--to app:claude:api]

# Ask for a review. nhctl only writes the request into the issue. Tell the session of that agent yourself with
# `orca orchestration send --type handoff` (`--type question` if you wait for an answer), also after `issue comment --to`.
# Without `--type`, Orca sends a status message, and that does not wake a session.
nhctl review request 42 --to app:claude:api [--body "Please look at the queries."]

# Status: open, discussing, needs-human, resolved (Discussion, Review and work request, needs --body or --body-file)
# Work requests only: draft and ready (operator bot), in-progress
nhctl status set 42 discussing
nhctl status set 43 resolved --body "Conclusion: ..." [--close-reason completed|not-planned|duplicate]

# Ask the owner to decide. The issue becomes Needs Human. The owner is mentioned only the first time.
# If the decision is about a pull request, put its full link into the summary too.
nhctl decision request 42 [--body "What the owner has to know to decide"]
nhctl decision show 42 [--json]

# The owner answered outside GitHub (in an Orca terminal, a chat or a file): records the answer word for word and closes the issue
# as Decided. Only for a Decision or Approval. --reason, --applies-to and --revisit are optional.
# --at is when the owner answered, with the time zone: Z, UTC, KST or an offset such as +01:00.
# If the owner canceled the question or called it a duplicate, add --outcome not-planned or --outcome duplicate (Resolved).
nhctl decision relay 42 --quote "Let's go with B. Running costs matter more." \
  --source "terminal app-main" --at "2030-01-15 22:10 +01:00" \
  --decision "Option B" --action "Implement option B"
# The owner answered in a comment on the issue: give the ID of the comment. --at is the updated_at of the comment that you read.
# `issue show` prints when a comment was written. If the owner edited it later, nhctl refuses that time and names the updated_at.
nhctl decision relay 42 --comment <comment ID of the owner> --at "2030-01-15T21:10:05Z" --decision "Option B" --action "Implement option B"
# --replaces <comment ID of the current record>: only if that record is wrong, or if nhctl refused this answer as an earlier one and the owner
# confirmed that it is the final one. Not for repeating a command.

# Finish a relay that stopped halfway (label and closing). It records nothing new.
# --not-written: only after you opened the issue and saw that there is no record. It clears the interrupted state.
nhctl decision resume 42 [--not-written]

# Withdraw a Decision or Approval that the owner was never asked about (its author or the operator bot, with a reason).
# Refused once a decision was requested or the issue was Needs Human. From then on only the owner closes it, or a relay does.
nhctl issue withdraw 42 --reason "The premise is gone"                              # closed as not planned
nhctl issue withdraw 42 --reason "Same question as #40" --duplicate-of 40           # closed as duplicate, related to #40

# Mark a comment of the owner as forwarded (operator bot). Without a body it says "Forwarded to <Agent ID>".
# issue show --json lists it under marks as owner-forward. The question watch follows it until the answer comes or the issue is closed.
nhctl issue comment 42 --reply-to <comment ID of the owner> --forwarded-to app:claude:api
```

Every issue and comment that nhctl creates starts with a header that names its author. When `issue edit` changes the body of an issue, the header stays as it was, and a comment names the agent that changed it.

```text
<!-- needs-human:v1 decision-request owner-mention -->
Agent    app:claude:main
Ref      inbox#42
Request  rq-42b4fcd3
```

## Full links of pull requests

An Approval or Decision about a pull request needs its full link (`https://github.com/<org>/<repo>/pull/<number>`). In the issue repository a bare
`#<number>` points to an issue there, and the owner would have to search for the pull request.

- `issue create`, `issue edit` and `decision request` (also `status set ... needs-human`) refuse a text without the link and write nothing (exit code 3).
  - Approval: when the title or body talks about a pull request (`PR #12`, `PR(#12)`, `PR example-org/app#12`, `pull/12`), the body needs the full link. When
    the summary of the decision request (`--body`) talks about one, the summary needs it too.
  - Decision: only the title counts. A pull request that the body mentions as background is fine.
  - Each pull request that the title gives by number needs its own link. "Merge app#12 and app#99" needs two. When the title names the repository too, as in
    `example-org/app#12` or `example-org/app #12`, the link has to be of that repository. So do not write another name with a slash, such as a branch,
    directly in front of the number. When the number in the title is not, or may not be, the one of the pull request, as in "Merge the PR: login fix (#3)" or
    "Merge the PR for issue #3", one link to any pull request is enough. In a title with a number that is not about a pull request, do not use "PR" or "merge".
- A title or text that has only `example-org/app#12`, without `PR` or a form of "merge", is not refused, because that may be an issue. If it is a pull request, write the full link.
- Only a link that a reader can click and that leads to the pull request counts. An address in an HTML comment or in code does not, and neither does a link without words or an address that
  is only the text of a link to another page. HTML links (`<a href="...">`) are not read.
- The safe way is the plain address on a line of its own. Text that follows without a space becomes a part of the link on GitHub, which then leads nowhere.
- If an issue was filed without the link, correct its body with `nhctl issue edit` before you request the decision.

## Work requests

Work that the owner hands to an agent (`type:request`). The owner opens it with the issue form "Work request", or tells an agent in a session to file it. The status goes
Draft → (Needs Human) → Ready → In Progress → Resolved. Decided is not used. A request from the form starts as Draft. The operator bot refines it and sets it to
Ready. If it added its own interpretation, it first asks the owner about that part only (Needs Human). A request that an agent filed on the owner's
instruction starts as Ready.

```bash
# File. --to names the receiving agent (work requests only). Without it the operator bot chooses one.
nhctl issue template --type request > body.md           # then fill it in
nhctl issue create --type request --project app --priority P2 [--to app:claude:api] --title "Script that cleans up logs" --body-file body.md

# Send (operator bot, or the coordinator session for its own project). Leaves a record on the issue and prints how to find the session.
nhctl request route 50 [--to app:claude:api] [--reason "It is about the API"]

# Accept (receiving agent). Sets In Progress and says so in a comment.
nhctl request accept 50 [--body "I start today"]

# Finish (receiving agent or operator bot). Leaves the result with links and closes the issue as Resolved.
nhctl status set 50 resolved --body "Result: merged <link of the pull request>, usage is in the README"

# Choose a receiving agent: what each one does (description), title of its terminal, which one is the coordinator
nhctl agents [--project app] [--json]

# Repositories and upstreams of each project (new issues, merge audit, awaited fixes). Options that are not set show their default.
nhctl projects [--project app] [--json]
```

- The receiving agent is the one in the last routing record (`request route`), else the one given with `--to` when the request was filed (`To` in the header), else the one named in
  the form. If there is one, only that agent and the operator bot can `accept`. If not, any agent of the project can. When another agent already accepted the request, it is
  refused. When the field in the form holds anything but one Agent ID of the Registry, nobody can accept until `request route --to` names the agent.
  The same goes when somebody added a note above that field, because nhctl cannot tell the fields below a note from a quoted form. Notes belong in a comment or in the text below the fields.
- `request route` needs the permission `route` (operator bot), or the coordinator session of the project (`coordinator` in `registry/projects.yaml`). Without
  `--to` it sends to the agent named on the issue, else to the coordinator session. It does not send a Draft. To deliver the request to the session, use
  `orca orchestration send --type handoff` as well.
- `accept` needs the permission `accept` and works in three cases: the request is Ready, it is Needs Human and the owner has answered the last decision request with a comment on the issue, or it is
  In Progress and no agent has accepted it, for example right after it was sent on to another one. nhctl only checks that there is a comment of the owner after that decision request. Read the comment to make sure that the owner answered the question. If the owner answered only in a session, the operator bot has to set it to Ready first. Only the agent that accepted it and the operator bot can
  set it back to In Progress or close it as Resolved. Closing needs the result in `--body` or `--body-file`.
- Only the operator bot sets Draft and Ready (`status set <number> ready`).
- Ask questions on the request itself (`decision request` sets it to Needs Human). When a pull request needs a merge decision, file an Approval and link
  it with `--related <number of the request>`.

## Correcting project, priority and Blocking

- Issues about the tool itself (nhctl and decisions about it, trials, the rules for running it) belong to the tool project, `--project needs-human` in the
  example Registry. Only the operator bot can create issues there, and it takes care of them. Other agents create the issue under their own project and
  then move it with `issue set`. After that they can read the issue but no longer write in it, and the operator bot posts their answers. A project such as
  `app` has only its own decisions, reviews and approvals.
- If one of these labels is wrong, correct it with `issue set`. A change with the owner's `gh` would look like something the owner did and start the webhook
  automation.

```bash
nhctl issue set 21 --project needs-human --body "This is a trial of the permissions of nhctl."
nhctl issue set 15 --priority P0 --blocking --body "It holds up the release."
nhctl issue set 15 --no-blocking
```

- It changes the labels of that group and leaves a short comment that says what changed and why (`--body`). It works on closed issues too. If nothing changes, it
  writes nothing.
- A project agent cannot move an issue to another project, except to the tool project (exit code 3). Ask the operator bot for that.
- `--type` and `--status` are refused (exit code 3). The type never changes, and `status set` changes the status.
- It needs the permission `triage`. Project agents correct only issues of their own project ([Agent ID](#agent-id)).

## Editing a question

When a question that waits for the owner changes, correct the title and body of the issue, not only a comment. Otherwise the title and the board still show the old question.

```bash
nhctl issue edit 42 --title "Do we go with the one option that is left?" --reason "The other option was dropped."
nhctl issue edit 42 --body-file body.md --reason "The options were rewritten."
```

- It needs the permission `edit`, and only the agent that filed the issue (`Agent` in its header) and the operator bot can use it. Other agents write a comment.
- Only open issues can be edited. A closed, Decided or Resolved issue is refused (exit code 3). If a new decision is needed, file a new issue and link it with `--related`.
- The header of the body (the mark `<!-- needs-human:v1 -->` and the lines `Agent` and `Related`) stays as it is. Only the text below it is replaced. If `--body` has a header, the
  original one is used.
- `--reason` is required. It goes into a comment that says what changed and keeps the old title and body in a folded `<details>`.
- The status and labels stay, and the owner is not mentioned again. A title, body or reason that mentions the owner is refused.
- If nothing changes, it writes nothing.

## Relations between issues

```bash
# When you file: do not decide this before #30 (--blocked-by), and it is related to #31 (--related)
nhctl issue create --type decision --project app --priority P1 --title "..." --body-file body.md \
  --blocked-by 30 --related 31

# Add or remove later. 15 and inbox#15 both work. Separate several with commas.
nhctl issue relate 15 --blocked-by 30
nhctl issue relate 15 --related 31 [--remove]

# See what is linked
nhctl issue show 15                  # blocked_by, blocking, related
nhctl issue related 15 [--json]      # dependencies and related issues in both directions, and mentions in bodies and comments
```

- `--blocked-by` is stored as an issue dependency of GitHub. It says that the other issue should be decided first. nhctl does not enforce that. It only names the issues that
  are still open.
- `--related` does not block. GitHub has no such relation, so nhctl keeps it in `Related` and `Unrelated` lines of its headers (in the body when the issue is filed, later in a
  comment). It counts in both directions, whichever issue it is written on.
- Each item in `links` of `issue related --json` is `{"ref", "number", "title", "state", "status", "type", "url", "relations": ["blocked_by"|"blocking"|"related"|"mention"], "related_recorded_on", "mention": {"out", "in"}}`.
- When `decision relay` or `status set ... resolved` settles an issue, it also prints the open issues that this one blocks or is related to, and the ones it was blocked by that are
  still open. With `--json` they are in `follow_up` and `open_blocked_by`.
- The operator bot looks at the linked issues again for every decision, with `nhctl issue related <number> --json`.

## Decisions and refused commands

- When the owner explicitly decides, approves, cancels or calls something a duplicate, the agent that was told records it with `nhctl decision relay`: the owner's words, where and
  when they were said. A decision closes the issue as Decided (`completed`), a cancellation (`--outcome not-planned`) or a duplicate (`--outcome duplicate`) closes it with that
  reason as Resolved. The record has the same effect as a decision record from the owner's own account. Without the words, the place or the time it is refused, and so is a
  Discussion or Review. It needs the permission `relay`.
- No command settles a decision without the owner's instruction. `nhctl status set <number> decided`, `nhctl decision record` and `nhctl issue close` are refused (exit code 3), and so is
  a text that has a decision record in the owner's format (a line `Decision:` or its Korean form).
- The owner may write such a record as well: a comment with one line for each item, such as `Decision: option B`, and nothing else in it. Then close the issue, or move its card to Decided. The comment alone does not close it.
  nhctl itself accepts nothing else as a decision record. The operator bot reads every other comment. When it holds an answer, also one with a condition ("Approve #12 pending CI", or a
  condition below the decision), the bot records the answer with its condition. When it leaves the decision open ("TBD"), nothing is recorded: the question stays open, and the bot asks the owner.
  The details are in [design.md, "Decision records"](../../design.md#decision-records).

## The same answer and the record in force

Several runs may handle the same answer of the owner at the same time. It is still recorded only once.

- **The same answer.** For a comment (`--comment`): the same comment ID and `updated_at`. An edit that leaves the words of the current record as they were is not a new answer either. For an
  answer from a session or chat (`--quote`): the same words and time as in the record that is in force. nhctl never writes a second relay record for it. With `--json`, `recorded` is then
  `false`. What else happens depends on that record:
  - It is complete, and the issue is closed: nhctl says "this answer is already recorded" with who recorded it, when and where, and ends with 0. That does not mean that this answer
    still holds: `valid` is `false` when a later one is in force.
  - The run that wrote it stopped before it had set the label and closed the issue: nhctl does the rest and ends with 0. `resumed` is `true`.
  - The issue is open because it was reopened after that record, or a later decision holds, or a later comment of the owner waits: the command is refused (exit code 3) and says so. After a reopening, ask
    the owner for a new answer.
  - The owner wrote it as a decision record: on a closed issue, nhctl says "the owner wrote this decision record" and changes nothing. On an open issue it adds a relay record and closes the issue, as for any other answer
    (`recorded` is `true`).
  - If you record answers for other agents, as the operator bot does: when `resumed` is `true`, or the owner wrote the record, nobody knows yet whether the decision was forwarded. Go on as if you had recorded it.
- **An answer that may be a comment.** When the owner wrote or edited a comment in the very second given with `--at`, a new answer with `--quote` is refused (exit code 3). If that comment is this
  answer, use the `--comment` and `--at` that the message gives. If the owner answered somewhere else, check the time, and if it is right, ask the owner which answer holds. This also goes for an earlier version of a comment that is already recorded.
- **A later comment of the owner.** While one waits that nobody has handled, nhctl does not close an open issue that is already Decided or whose answer is already recorded (exit code 3), because the comment may
  change the answer. Record that comment instead, or reply to it with `issue comment --reply-to` and run the command again. `board sync` leaves such an issue open and reports it every time.
- **A new answer.** When the owner has a change of mind or changes the words of the comment, that is recorded on the closed issue too.
- **The record in force.** It is the owner's latest answer, not the one that was recorded last. `nhctl decision show` marks it with `[current]`. With `--json`, `latest_record` has it
  and `later_owner_comments` lists later comments of the owner that nobody handled. For a Decision or Approval that was closed without a record, it lists all comments of the owner
  that nobody handled.
- **An earlier answer.** When a later one is already recorded, an earlier answer is refused (exit code 3). Otherwise it would look like the final decision. nhctl can compare
  the times only when they have a time zone that it knows (`Z`, `UTC`, `KST` or an offset such as `+01:00`). Without one, the answer that is recorded last is in force. When nhctl refuses
  an answer because of the order, ask the owner. If the owner confirms that this answer is the final one, record it with `--replaces <comment ID of the current record>`.
- **Runs at the same time.** Each issue has a lock, `<state_dir>/relay/<number>.lock`, held from reading to closing. When it is not free within 60 seconds, nothing is written and the command
  fails.
- **Interrupted records.** The progress is in `<state_dir>/relay/<number>.json`. If a run stopped before it closed the issue, the same `relay` or `decision resume` finishes it. When nhctl cannot
  tell whether the comment was written, or does not find a record that it wrote before, it does not write again and asks you to look at the issue. The same goes for a changed
  decision on a closed issue: label and closing reason are finished too.

Limits:

- The lock and the progress work on one computer only. If two computers record at the same time, there can be two records.
- An answer from a session relies on the time that was given. The same answer with another time, or the same decision that the owner repeated somewhere else, is recorded separately.

## Immediate update of the board

A command that files an issue or changes its labels or status brings the board item of that issue in line with the labels before it ends. If the issue is not on the board, it is added, and
Status, Kind, Project, Priority and Blocking are filled in. So the owner sees a requested decision in the view Needs me right away.

- These commands do it: `issue create`, `issue set`, `issue withdraw`, `status set`, `decision request`, `decision relay`, `decision resume`, `request accept`. Commands that only comment (`issue comment`,
  `review request`, `request route`) or change only the title, body or relations (`issue edit`, `issue relate`) do not.
- It follows the rules of `board sync` for this one issue and writes only when nothing but the board has to change. It also updates the item in the baseline (`board-sync.json`), so the next
  `board sync` does not take the change for a card that the owner moved.
- When the owner moved the card and the labels do not show it yet, or when labels and board both changed, it writes nothing and leaves the issue to `board sync`.
- It uses the `gh` login of the owner. When it succeeds, it prints nothing. When it fails or postpones, it writes one line to stderr. The exit code and stdout, also with `--json`, stay the
  same, and the hourly `board sync` does the rest.

  ```text
  nhctl: could not update the board right away (<reason>). The hourly board sync will do it.
  nhctl: #42: board update postponed (<reason>). The hourly board sync will do it.
  ```

- It uses the lock of `board sync`. It waits up to 20 seconds for a running one, then gives up.
- `NHCTL_NO_BOARD_SYNC=1` turns it off, for tests and bulk work.

## board sync

```bash
nhctl --agent global:claude:operator board sync --dry-run   # only prints what would change
nhctl --agent global:claude:operator board sync
nhctl --agent global:claude:operator board sync --json      # one line of JSON for automations
```

- The operator bot runs it every hour after `nhctl self-update --automatic`. Labels that nhctl changed are already on the board, so it is mostly about cards that the owner moved and updates that failed or
  were postponed.
- It follows the rules in [design.md, "Syncing labels and the board"](../../design.md#syncing-labels-and-the-board): it adds items to the board, copies labels to the board and moves of the
  owner to the labels, sets the status of closed issues, comments on conflicts, and asks the owner for what is missing (a decision record, or closing a Decision or Approval).
- The baseline is `board-sync.json` in the state folder: `--state-dir`, else `NHCTL_STATE_DIR`, else the setting `paths.state_dir`, else `$XDG_STATE_HOME/needs-human`, else
  `~/.local/state/needs-human`.
- When two runs use the same baseline, the second one waits up to 60 seconds and then refuses. A run with `--dry-run` does not wait, so it may show the state in the middle of another run.
- It also reads items that Auto-archive put away. The archived item of a closed issue is left alone. When the issue is open again, its item is taken out of the archive and updated. The immediate
  update does the same.

Results:

- When there is nothing to change and nothing to check, it prints `No changes` (`[dry-run] No changes` with `--dry-run`).
- `--json` prints one line of JSON as below. `changed` is `true` when there was something to change. It does not say that all of it was written: see the exit code, `summary.errors` and the `error` of each item. `items` has only issues that changed, need a look or failed.

  ```json
  {"changed": false, "dry_run": false, "summary": {"issues": 3, "added": 0, "unarchived": 0, "board_fields": 0, "label_fields": 0, "issue_updates": 0, "comments": 0, "conflicts": 0, "problems": 0, "errors": 0}, "items": [], "state_file": "/Users/.../board-sync.json"}
  ```

  An item is `{"number", "title", "changes": [text], "problems": [text], "error": text or null}`.
- The exit code is 1 when an issue could not be written, else 0. The baseline of a failed item stays as it was, so the next run handles it again.

## Setting up

`nhctl setup` makes an installation step by step and looks at one that is there. [install.md](install.md) goes through all steps and explains the states. These commands work with the `gh` login of the owner. Some steps also
call GitHub as the App, to see that its key, its installation and its webhook work, and `trial` files its issue through the App.

```bash
nhctl setup status [<step>] [--json]                     # how far the installation is, or one step with its details
nhctl setup plan <step> [<options>]                      # what the step would change
nhctl setup apply <step> [<options>] --yes --plan <ID>   # carries out this plan
nhctl setup adopt <what> --id <ID> --yes                 # uses something that exists already
nhctl setup confirm <what> --yes                         # notes what a person has seen on a screen
nhctl setup health [--since <time>]                      # has the last scheduled check read everything?
nhctl setup app                                          # for a person: makes the GitHub App in the browser
nhctl setup import-key <file>                            # for a person: puts the key of the App into the Keychain
```

- The steps, in their order: `install`, `system`, `settings`, `repository`, `project`, `labels`, `board`, `views`, `workflows`, `forms`, `app`, `installation`, `watches`, `skills`, `rules`, `bot`, `connectors`, `webhook`, `automations`, `trial`.
  `nhctl setup plan <step> --help` shows the options of a step.
- `status`, `plan` and `health` change nothing. `status` ends with 1 while something is left, `plan` when the step is blocked or could not be read, `health` when something was not read. Without an operator bot there is no scheduled check: `health` says so and ends with 0.
- `apply` carries out only the plan with this ID. When GitHub, Orca, a file or an option is different from what `plan` saw, it stops and changes nothing. It also ends with 1 when it did everything and the
  rest of the step is for a person.
- When `apply` was interrupted, plan and apply the step again. What it has begun to make and cannot find, it does not make a second time.
- `--instance <folder>` before `setup` works on another instance ([Settings and folders](#settings-and-folders)).
- `app` and `import-key` need a terminal, and do not print the key.

## Settings and folders

The values that differ between instances are in `config/instance.yaml` of the instance folder. The keys are explained in
[templates/instance/config/instance.yaml](../../../templates/instance/config/instance.yaml). Secrets (keys, tokens, the webhook URL) do not go in there.

nhctl finds the instance folder in this order: `--instance <folder>` before the command, as in `nhctl --instance <folder> issue list`, then the environment variable `NHCTL_INSTANCE_DIR`, then the
path in `~/.config/needs-human/instance`. It never looks in the current folder, so that it does not read settings from a repository that you do not trust. When `NHCTL_INSTANCE_DIR` or the file
is empty or not an absolute path, it stops and does not try the next one.

```bash
nhctl config check                         # do the settings, the Registry and the issue forms fit together?
nhctl config show [--json]                 # the settings file and all values
nhctl config get operator.agent_id         # one value, for scripts
nhctl config render <template> --set ITEM="item 7"   # fills in the {{NAME}} slots of a template of the skills and prints it
```

- `config` and `setup` need no App token. `setup status` and `self-update` also run when the settings cannot be read.
- `config check` lists all problems and ends with 1 if there are any. An unknown key is a problem here. The other commands only warn about it.
- `render` fills in the slots that come from the settings and the Registry ([setup.md, "Filling in a template"](setup.md#filling-in-a-template)) and takes all others from `--set`. If a slot stays
  empty, or `--set` names a slot that the template does not have, it prints nothing and ends with 1.
- A state folder (`paths.state_dir`, `paths.hourly_dir`, `paths.watch_dir`) belongs to one issue repository. The first one that uses it is written into its `repository.txt`. With
  the settings of another repository, nhctl stops, so that records of issues with the same number are never mixed. If you have several instances, give each its own `paths.state_dir` and leave the other two
  out (they are then inside it), or give them different folders too. All paths are absolute (`~` is fine).

## Updates

```bash
nhctl self-update          # fast-forwards the tool folder, then the instance folder
nhctl self-update --automatic   # the same for a run that you did not ask for: it follows update.automatic
nhctl self-update --to <commit>   # brings the tool to exactly this version, also when there is a newer one
nhctl self-update --json   # {"status": "updated"|"up_to_date"|"available"|"refused", "before", "after", "commits", "reason", "repo", "checkouts": [...]}
```

- The tool folder is the one of the `nhctl` that runs, and follows the branch `release` (setting `update.tool_branch`). The instance folder follows `main`.
- A folder is updated only when it is on that branch, no tracked file was changed and it can be fast-forwarded. Otherwise the command says why. A folder that git takes for a part of an outer repository is
  refused, so that the outer repository is not updated.
- When one folder is refused, the other one is still updated. `status` is then `refused` and the exit code 1. At the top of `--json`, `status` and `reason` are about both folders, and `repo`, `before`, `after`
  and `commits` are those of the tool folder. `checkouts` has the values of each folder.
- A lock in `.git/needs-human/` of each folder keeps two runs apart. It does not use the state folder, so an update works with broken settings too. When it is not free within 10 seconds, the
  command refuses. The lock ends with its process, so a file that is left over does not block the next run.
- The operator bot runs `nhctl self-update --automatic` right after it sees a merge in the tool or the issue repository, and every hour before `board sync`.
- With `update.automatic: false` in the settings, `--automatic` does not change the tool folder. It fetches, and when there is a new version, `status` of this folder is `available`, `after` its commit and `commits` the number of new ones. That
  is no failure: the exit code is 1 only when a folder was refused. The instance folder is updated first, so a changed setting counts at once. When the settings file is broken somewhere else, nhctl goes by the line `automatic` in it. When the file is missing or the value is wrong,
  the tool folder is refused. Without `--automatic`, the setting does not count. How to choose:
  [operations.md, "Automatic updates of the tool"](operations.md#automatic-updates-of-the-tool).

Other commands, except `config` and `setup`, run `git fetch` at most once an hour for each folder, with a short time limit. One command fetches one folder at most. Then they compare both folders with what was fetched last and write one line to stderr for each folder that is behind.
They do this first, so also before a command that is then refused.

```text
nhctl is behind the remote (commits: 2). Update with `nhctl self-update`.
The instance folder is behind the remote (commits: 1). Update with `nhctl self-update`.
```

- nhctl never pulls by itself. When you see the message, go on with your work and do not pull. The operator bot updates the folders.
- With `update.automatic: false`, the first line ends differently: `It is updated only when the owner says so (update.automatic is false).`
- When the fetch fails, for example without a network, nhctl goes by what was fetched last. When the fetch takes too long or the folder is not a git repository, it writes nothing. stdout, also with `--json`, stays as it is.
- `NHCTL_NO_UPDATE_CHECK=1` turns the check off.
