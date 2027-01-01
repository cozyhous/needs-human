# Design of needs-human

Decisions, reviews and approvals that come up in several Orca projects are collected in one private GitHub repository, the issue repository. Codex and Claude agents write their
reasons and opinions into its issues. The owner sees the priorities of all projects in one place and decides. Decisions and the reasons for them stay on GitHub after a session has
ended or was replaced.

The tool and the instance are separate. Values that differ between instances (names of repositories, the owner, the board, the App, the operator bot) are not in this repository. They are
in the instance folder, a checkout of the issue repository ([Instance settings](#instance-settings)). In the examples, the project is `app` and the issue repository is `inbox`. To set
everything up from the beginning, follow [install.md](manual/en/install.md), or [setup.md](manual/en/setup.md) by hand. The commands are described in [commands.md](manual/en/commands.md).

## Assumptions and limits

**Assumptions**

- The issue repository is a private repository of the owner's personal account, and the board belongs to the same account. An organization can be used for both (`board.owner`), but this was not tried yet.
- The GitHub App is installed on the issue repository only. Its only permission is Issues, read and write (GitHub adds Metadata, read).
- Labels are the source of truth, the board is a copy. Projects are built and run in their own Orca workspaces.

**Limits found by trying**

- The installation token of the App has the permissions `issues:write` and `metadata:read` and reaches the issue repository only. It cannot even read a board of a personal account (GraphQL
  answers `NOT_FOUND`).
- With the owner's token, GraphQL can create board fields, replace the options of Status, create views and set their filters. The REST API can also give a new view its grouping and its sorting, but not change them
  later. It refuses to sort by Updated (`unsupported_ids`), so a person sorts those two views on the page. For a personal account its address takes the login, not the number of the account as documented. The order of the tabs and the built-in workflows can only be changed on the page of the board.
- According to the GitHub documentation, the webhook for changes of board items (`projects_v2_item`) exists only for boards of organizations. When a card is moved on a board of a personal
  account, no event arrives.

What is not decided yet is under [Open items](#open-items).

## Components and responsibilities

| Component | What it is responsible for |
| --- | --- |
| **GitHub Issues** | The original of every decision, discussion, review and approval, with the reasons and the decision record. Labels hold type, project, status, priority and Blocking. |
| **GitHub Projects board** | Shows the priorities of all projects and what waits for a decision, in fields copied from the labels. |
| **GitHub App** | The only way for agents to write to the issue repository. Issues, comments and label changes are recorded under the bot account of the App. |
| **Orca** | Runs the Codex and Claude sessions, manages the workspaces, delivers messages between sessions (`orchestration send`) and runs the automations of the operator bot: the one that receives the webhook of the App, and the hourly check. |
| **Operator bot** | Runs the issue repository: takes in new issues, syncs labels and the board, delivers to sessions, looks after what is left to do. |
| **Report bot** (optional) | Reads the issues for a weekly report. It does not write to the issue repository. |
| **Owner** | Makes the decisions, approves or rejects, and has the last word on priorities. |

## Issues and decisions

The issue repository holds decisions, discussions, reviews, approvals and the work requests of the owner, all on one board. Implementation tasks, bugs and the details of a work request stay in the
repositories where the development happens, and the issue links to the issues and pull requests there. Work requests are here so that the owner sees handed-out work and its results on the
same board as the decisions. That does not move the implementation into the issue repository.

Only the owner can see the issue repository. Decisions and conclusions stay in it. A conclusion is written to a project repository only when the owner explicitly asks for that in the decision
([Leaving conclusions in the project repository](#leaving-conclusions-in-the-project-repository)).

### Issue types and who handles them

| Type | Handled by | What it is for |
| --- | --- | --- |
| **Decision** | the owner | A technical, product or policy choice and the reasons for it |
| **Discussion** | agents | Exchanging opinions and the conclusion. If a person has to choose, that becomes a Decision of its own, linked to the discussion |
| **Review** | agents or the owner | Opinions on a design or an implementation. Permission to carry something out goes into an Approval |
| **Approval** | the owner | Approving or rejecting one particular action, such as a deployment or a migration |
| **Request** (work request) | the receiving agent | Work that the owner hands out: the task, background, when it is done, scope and limits, related issues and pull requests, and links to progress and result ([Work requests](#work-requests)) |

### States and transitions

There are eight states. Draft, Ready and In Progress are for work requests only. Every issue has exactly one `status:*` label.

| State | Label | Issue | Meaning |
| --- | --- | --- | --- |
| Open | `status:open` | open | Filed. Background and options are not worked out yet |
| Discussing | `status:discussing` | open | Background, options, recommendation and consequences are being worked out |
| Draft | `status:draft` | open | A work request that the owner opened with the form and the operator bot has not refined yet |
| Ready | `status:ready` | open | A work request that is refined and can be sent |
| In Progress | `status:in-progress` | open | The work request is being worked on. The last acceptance or routing record on the issue tells which agent has it |
| Needs Human | `status:needs-human` | open | Waits for the owner |
| Decided | `status:decided` | closed | The owner decided, approved or rejected |
| Resolved | `status:resolved` | closed | A conclusion was reached, a review or the work is finished, or the issue was canceled or closed as a duplicate |

**Open → Discussing.** After filing the issue, the agent works out the background, the options, a recommendation and the consequences. When everything needed for the decision is already there, the issue
goes straight to Needs Human.

**Discussing → Needs Human.** The agent writes down the question for the owner, the options, the recommendation, and what a delay would block. When more reasons are needed, the issue goes back
to Discussing.

**Needs Human → Decided.** Only for a Decision or Approval. Usually the owner answers in plain words, in a comment or in a session, and an agent or the operator bot leaves a
relay record with the owner's words and closes it ([Decision records](#decision-records)).

**Discussing → Resolved.** An agent can close a Discussion or Review with the conclusion or the result of the review. When there are new reasons, the issue is opened again with a quote of the earlier record.

**Work requests** go Draft → (Needs Human) → Ready → In Progress → Resolved. One that was opened with the form starts as Draft, one that an agent filed on the owner's instruction starts as Ready. When the operator
bot only brought the draft into the usual structure, it sets it to Ready. When it added an interpretation or an assumption, it asks the owner about that part only, with the request in Needs Human, and sets it
to Ready once the owner has confirmed. Requests are sent when they are Ready. The receiving agent accepts with `nhctl request accept`, which sets In Progress (from Ready, from Needs Human after the owner
answered the last decision request with a comment on the issue, or from In Progress when no agent has accepted it, for example after it was sent on), and closes it as Resolved with the result. If it has to wait for an answer of the owner meanwhile, it sets Needs Human, and In Progress again afterwards. Open, Discussing and Decided are not used. Only the
operator bot sets Draft and Ready. Draft is a state of its own so that the owner's intention can be checked before work starts.

**Canceled and duplicate** are not states. The issue is closed on GitHub as `not planned` or `duplicate`, with a comment that says why, and becomes Resolved. A Decision or Approval is closed that way by the owner, or by
an agent that the owner told to, with a relay record (`nhctl decision relay --outcome not-planned|duplicate`).

**Withdrawing.** A Decision or Approval that the owner was never asked about can be closed by the agent that filed it or by the operator bot, with `nhctl issue withdraw`. "Never asked" means that there is no decision
request on it and that it is not and never was Needs Human. A reason is required. The issue is closed as `not planned`, or as `duplicate` with a `related` link to the original (a project agent can name only an issue
of its own project). This does not replace a decision of the owner, because the owner has not seen the question yet: the side that filed it takes back something that was wrong or filed twice. Once a decision was
requested, only the owner closes the issue, or an agent does with a relay record of the owner's words.

Who can change what:

| Change | Agents | Owner |
| --- | --- | --- |
| Move between Open, Discussing and Needs Human | yes | yes |
| Send a work request (`nhctl request route`) | the operator bot (`route`), and the coordinator session for its own project | names the receiving agent when filing |
| Set a work request to Draft or Ready (`status set ready`) | only the operator bot | yes |
| Accept a work request, In Progress (`nhctl request accept`) | the receiving agent and the operator bot (`accept`), from Ready, from Needs Human after the owner answered, or from In Progress when it was sent on to that agent | yes |
| Close a work request as Resolved with its result | the agent that accepted it and the operator bot | yes, also as canceled |
| Change the labels for project, priority and Blocking (`nhctl issue set`) | yes (`triage`) | yes |
| Edit title and body of an open issue (`nhctl issue edit`) | the agent that filed it and the operator bot (`edit`) | yes |
| Close a Discussion or Review as Resolved | yes | yes |
| Close a Decision or Approval as Decided | only what the owner decided or approved, with a relay record (`nhctl decision relay`) | yes |
| Close a Decision or Approval as canceled or duplicate | only when the owner said so, with a relay record (`--outcome not-planned` or `duplicate`) | yes |
| Withdraw a Decision or Approval that the owner was not asked about (`nhctl issue withdraw`) | the agent that filed it and the operator bot (`edit`), only while no decision was ever requested | yes |

The operator bot may copy to the labels what the owner did on the board or by closing an issue ([Syncing labels and the board](#syncing-labels-and-the-board)). That repeats an action of the owner. The decision itself is
the owner's comment together with the owner's closing of the issue, or the relay record of an answer that the owner gave directly.

### Labels

Labels are named `<group>:<value>`. `blocking` is either there or not, so it has no value. Every issue has one label each of the groups `type`, `project`, `status` and `priority`.

| Group | Label | Color | Meaning | Board field: value |
| --- | --- | --- | --- | --- |
| Type | `type:decision` | `#8250df` | A technical, product or policy choice for the owner | Kind: Decision |
| Type | `type:discussion` | `#218bff` | Agents exchange opinions and reach a conclusion | Kind: Discussion |
| Type | `type:review` | `#2da44e` | Review of a design or an implementation | Kind: Review |
| Type | `type:approval` | `#bf3989` | Approving or rejecting one particular action | Kind: Approval |
| Type | `type:request` | `#bc4c00` | Work that the owner hands out | Kind: Request |
| Project | `project:<key>`, such as `project:app` | `#0e8a7d` | A project | Project: `<key>` |
| Project | `project:needs-human` | `#0b7285` | The tool itself (nhctl, rules for running it, trials) | Project: needs-human |
| Status | `status:open` | `#8c959f` | Filed, background and options not worked out yet | Status: Open |
| Status | `status:discussing` | `#218bff` | Background, options and recommendation being worked out | Status: Discussing |
| Status | `status:draft` | `#d0d7de` | Work request that is not refined yet | Status: Draft |
| Status | `status:ready` | `#1f883d` | Work request that can be sent | Status: Ready |
| Status | `status:in-progress` | `#0969da` | Work request that an agent accepted | Status: In Progress |
| Status | `status:needs-human` | `#e16f24` | Waits for the owner | Status: Needs Human |
| Status | `status:decided` | `#2da44e` | The owner decided, approved or rejected | Status: Decided |
| Status | `status:resolved` | `#8250df` | Conclusion or review finished, canceled, duplicate | Status: Resolved |
| Priority | `priority:P0` | `#cf222e` | Needs a decision at once | Priority: P0 |
| Priority | `priority:P1` | `#e16f24` | Needs a decision in this cycle | Priority: P1 |
| Priority | `priority:P2` | `#d4a72c` | Needs a decision by the next cycle | Priority: P2 |
| Priority | `priority:P3` | `#8c959f` | Can be decided when there is time | Priority: P3 |
| Blocking | `blocking` | `#b60205` | A delay would block work | Blocking: Yes (empty without the label) |

The default labels that GitHub creates with a repository (`bug`, `duplicate` and so on) stay, but these rules do not use them.

**The tool project.** One project receives the issues about the tool itself: nhctl and decisions about it, trials, and the rules for running it. Its key is `needs-human` in the examples and can be another
one. nhctl takes the project whose `coordinator` is the operator bot for the tool project. The operator bot looks after it, and it writes no conclusions to another repository (it has no `write_back`). The other
projects have only their own decisions, reviews and approvals. A wrong project is corrected with `nhctl issue set <number> --project <key>`. The operator bot and the agents correct labels only that way, through the
App: a change with the owner's `gh` would look like an action of the owner and start the webhook automation.

### Board fields and views

The board fields are copies of the labels. No value exists only on the board.

| Board field | Kind of field | Options | Label |
| --- | --- | --- | --- |
| Status (built in) | single select | Open, Draft, Discussing, Ready, In Progress, Needs Human, Decided, Resolved | `status:*` |
| Kind | single select | Decision, Discussion, Review, Approval, Request | `type:*` |
| Project | single select | the keys of the projects, needs-human | `project:*` |
| Priority | single select | P0, P1, P2, P3 | `priority:*` |
| Blocking | single select | Yes (empty: does not block) | `blocking` |

The field for the type is named Kind because GitHub reserves the name `Type` on a board for its own issue types.

| View | Filter | Sorting and grouping (set on the page) | For |
| --- | --- | --- | --- |
| Needs me | `status:"Needs Human"` | Priority ascending | what the owner has to decide now. The default view |
| All | none | columns by Status, grouped by Project, Updated descending | everything |
| Blocked | `is:open blocking:Yes` | Priority ascending | what blocks work |
| Discussing | `is:open status:Discussing` | Priority ascending | what is being worked out |
| By Project | `is:open` | grouped by Project, Priority ascending | open issues of each project |
| Decisions | `kind:Decision,Approval` | grouped by Status, Updated descending | decisions and approvals, including closed ones |
| Work Requests | `kind:Request is:open` | grouped by Status, Priority ascending | handed-out work and how far it is |

### Syncing labels and the board

Labels are the source of truth, and the board fields follow them. When nhctl files an issue or changes its labels or status, it brings the board item of that issue in line at the end of the same command (the
immediate update). The hourly `board sync` of the operator bot copies the cards that the owner moved to the labels, and makes up for immediate updates that were postponed or failed. The board is written with the
owner's token (scope `project`), because the App has no access to a board of a personal account.

- **New issues.** A new issue is added to the board, and its fields are filled in from the labels. For an issue that was opened with a form, the answers for project, priority and Blocking become labels first. From then
  on the labels count, not the answers in the body.
- **Labels to the board.** A label that nhctl changed is on the board right away. Everything else (the owner changed a label on GitHub, an immediate update was postponed or failed) follows with the next sync.
- **Board to labels.** A board of a personal account sends no event when a card is moved, so the operator bot finds this by reading the board every hour.
- **Baseline.** For each item, the sync remembers the values on which labels and board last agreed. The next one compares with them:
  - Only the labels changed: the board follows.
  - Only the board changed: the owner moved the card, so the labels follow.
  - Both changed: the board goes back to the value of the labels, and a comment on the issue names the value that was on the board.
  - No baseline for the item: the board is filled in from the labels.
- **Closed issues.** When an issue was closed, its state follows from the closing reason and the type.
  - Decision or Approval closed as `completed`: Decided. If the owner left no decision record, the owner is asked for one, once.
  - Discussion, Review or work request closed as `completed`: Resolved.
  - Any type closed as `not planned` or `duplicate`: Resolved.
  - For a Decision or Approval this holds only when the owner closed it, or when the App closed it and a relay record with the same closing reason exists (for `completed`, a decision record of the owner will do as
    well). An issue closed with a relay record, or withdrawn before the owner was asked, already has its record, so nobody is asked or notified. When any other account closed the issue, the state stays as it
    was and a comment says so.
- **The owner moves a card to Decided.** The labels follow. If there is no decision record of the owner, the issue stays open and the owner is asked for one.
  It also stays open while there is a comment after the record that nobody has handled, because that may be another answer. The sync reports it, and the operator bot records the comment or replies to it.
- **The owner moves a Decision or Approval to Resolved.** The issue stays open and its status label stays. The move does not say why the issue should be closed, so the owner is asked once to close it with a
  reason, `not planned` or `duplicate`. After that, the rules for closed issues apply.
- **Built-in workflows of the board.** Only Auto-add to project and Auto-archive items are on. All others are off: they change Status, close issues or put more issues on the board (Item closed, Pull request linked to issue, Auto-add sub-issues to project and so on). What
  they change cannot be told apart from what the owner moved. Item closed also knows only one status for all closed issues, so it could not tell Decided from Resolved. Auto-add only puts new issues on the
  board and changes no field.
- **Archive.** Auto-archive puts away the item of a closed issue (Decided or Resolved) that did not change for 14 days. An archived item is no longer in the views but keeps its values, and can be seen and restored on
  the archive page of the board. Comments, labels, closing, reopening and changes of a board field all count as a change. The sync treats archived items like this:
  - It reads them along with the others, and does not take them for missing and add them again. Adding an item that is archived would restore it, and the fields of an archived item cannot be changed.
  - The archived item of a closed issue is finished. Its fields are neither compared nor written, and the baseline keeps the values from before. If a label changes later (for example with `issue set`), the board stays
    as it is, without a warning. Work on the label side, such as setting the state from the closing reason, is done as usual.
  - When the issue is open again, somebody has to look at it again. Its item is taken out of the archive and synced as usual. Because the baseline has the values from before, labels that changed meanwhile go to the
    board, and the old values on the board are not taken for a move of the owner. When the owner reopens the issue on GitHub, the webhook wakes the operator bot and its `board sync` does this. When an agent
    reopens it with `decision request` or `status set`, the immediate update does. To hide an open item, close the issue. An open issue that somebody archived comes back with the next sync.
- Agents do not edit the board. Their nhctl commands only copy label values to it.

**How `nhctl board sync` works.** The operator bot runs it every hour, after `nhctl self-update --automatic` ([The shared CLI](#the-shared-cli-nhctl)). The baseline is
`~/.local/state/needs-human/board-sync.json` (under `$XDG_STATE_HOME` when that is set, and in another folder with `--state-dir`, `NHCTL_STATE_DIR` or the setting `paths.state_dir`). With `--dry-run` it only prints what it would change.

- When nothing changed and nothing needs a look, it prints one line, `No changes`. With `--json` it prints one line of JSON, with `"changed": false` and `"items": []` in that case. The exit code is 1 when an issue could
  not be written, else 0, whether something changed or not.
- The rules for closed issues apply when an issue was closed since the last sync or its closing reason changed. When the owner moves the card of a closed issue that was handled before, the ordinary comparison decides.
- When the owner moves a Discussion, Review or work request to Resolved, it is closed as `completed`. When a closed item is moved to Open, Discussing or Needs Human (a
  work request also to Draft, Ready or In Progress), the issue is opened again.
- While a Decision or Approval that was moved to Resolved waits for the owner to close it, the board shows Resolved and the label keeps its old value. If the label changes meanwhile, the board follows it and the wait is
  over. If the owner moves the card again, the ordinary comparison decides.
- An open Decision or Approval that was moved to Decided is closed when it has a decision record of the owner. Without one the owner is asked once, and the issue is closed by the first sync that finds the record. When
  the owner opened a Decided issue again, it is not closed again. The sync knows that from its baseline, and from the events of the issue when the baseline does not show it.
- The board goes back to the value of the labels when a Discussion, Review or work request is moved to Decided, when an issue that is not a work request is moved to Draft, Ready or In Progress, when a required field
  (Status, Kind, Project, Priority) is emptied, or when the value has no label. Only a move to Decided, Draft, Ready or In Progress also gets a comment.
- When an issue has several labels of one group, or one with an unknown value, that field is not synced and is named in the output.

**The immediate update** exists so that the owner sees a requested decision in the views at once and not only after the next hourly check.

- It belongs to the commands that file an issue or change its labels or whether it is open: `issue create`, `issue set`, `issue withdraw`, `status set` (also Draft and Ready), `decision request`, `decision relay`, `decision resume` and `request accept`.
  Commands that only comment (`issue comment`, `review request`, `request route`) or change the title, body or relations (`issue edit`, `issue relate`) change no board field and do not need it. When a command
  fails after it has changed labels, the issue is still updated.
- It plans this one issue by the rules of `board sync`. When only the board has to be written (adding the item, and the values of Status, Kind, Project, Priority and Blocking), it does that and updates the baseline of the item,
  so that the next `board sync` does not take the change for a move of the owner. An issue that Auto-add has not added yet is added.
- It is postponed when a label, the issue or a comment would have to be written or something needs a look: the owner moved the card and the labels do not show it yet, labels and board both changed, another account
  closed a Decision or Approval, or the answers of a form still have to become labels. Then it writes nothing and leaves the baseline alone, and the `board sync` of the operator bot handles it and tells the
  owner. That way the command of an agent never overwrites a move of the owner or does the work of the operator bot.
- It shares the lock file `board-sync.lock` with `board sync`. The immediate update waits up to 20 seconds for it and then gives up. `board sync` waits up to 60 seconds, except with `--dry-run`, which takes no lock.
- The board is written with the `gh` login of the owner. When `gh` is missing, has no scope `project` or fails, the command prints one line to stderr and still succeeds, with the same exit code, stdout and `--json`
  output. When the update succeeds, nothing is printed. `NHCTL_NO_BOARD_SYNC=1` turns it off, for tests and bulk work.

### Issue forms

The instance folder has one form for each type in `.github/ISSUE_TEMPLATE/`: Decision, Discussion, Review, Approval and Work request. They are made from the examples in `templates/instance/issue-forms/<language>/` with
`nhctl config render`. Without an operator bot, these five forms come from `templates/instance/issue-forms/<language>/without-bot/`. Blank issues are turned off for everybody without write access. GitHub still offers them to the owner.

- In all forms: project, priority, background, related issues and pull requests, and a confirmation that there are no secrets. In all but the work request: Blocking, options, recommendation and reason, what a delay would block, and
  who requested it (an Agent ID).
- For one type: the question to decide (Decision), the action to approve with target, pull request, command and version, and its risks and how to undo it (Approval), the topic and the participating agents (Discussion), what to
  review, the scope and the reviewing agents (Review), and the task, when it is done, scope and limits, and the receiving agent (Work request).
- Pull requests are given with their full link (`https://github.com/<org>/<repo>/pull/<number>`). In the issue repository a bare `#<number>` points to an issue there, and the owner would have to search for the pull request.
- A form sets the labels `type:*` and `status:open` (`status:draft` for a work request) and puts the issue on the board. A Decision or Approval is assigned to the owner.
- A form cannot set labels from the answers in its dropdowns. The labels for project, priority and Blocking are set the first time `board sync` processes the issue. nhctl reads only the selection fields at the start of the
  body, because the free text below them may quote a form. When somebody added a note above or between these fields, the fields below the note count as unreadable: they are not used, and nhctl says how to set the value.
- Issues that nhctl files do not use the form. `nhctl issue template` prints its text sections for the body. The selection fields (project, priority, Blocking, receiving agent, who asks) are options of `issue create`, which
  sets the labels and the header from them. nhctl does not check whether a body has these sections.

### Decision records

Decisions are the owner's. When the owner explicitly decides or approves something, the agents do as they were told. If that answers a question in the issue repository, the agent quotes the owner's words in a record made with
`nhctl decision relay`, and that record makes the issue Decided (see "Relaying an answer" below). No agent settles a decision without the owner's instruction.

The owner can also write the record themselves, without a relay: a comment in this format, and then they close the issue. For an answer in plain words this is not needed.

```text
Decision: <the option you chose / approved / rejected>
Reason: ...
Applies to: <repository, issue, pull request, environment>
Revisit when: <what would make you reconsider>
```

- nhctl reads this format in English and in Korean, whatever the language of the instance is. The titles can be in upper or lower case, bold (`**Decision:** A`), or items of a list (`- Decision: A`). Only the decision is required. The
  examples of the other items may stay in.
- The comment holds the record and nothing else: each item once, in one line of plain text, without Markdown links, HTML or struck-through text. A plain URL is fine. A decision that is missing, still open ("TBD", also with a reason behind it) or a question does not count as a decision record, and
  neither does an approval that waits for something ("Approve #12 pending CI"). The operator bot relays such an approval with its condition. When nothing was decided yet, it records nothing and asks the owner, and the question
  stays open. When the words leave it in doubt whether something was decided, nhctl takes it as still open.
- nhctl does not interpret any other comment, also not one with a `Decision:` line and a condition below it. The issue is not closed because of it. The operator bot reads the comment like any other comment of the owner, and relays it when it
  holds an answer.
  Closing an issue by mistake is worse than one more step.

Agents ask for decisions and add reasons. They never write a record in this format, and nhctl refuses a text of an agent that has one. When the target of an Approval changes (a command, a version), the earlier approval no longer
counts and a new one is needed.

**Relaying an answer.** The owner may answer a Decision or Approval, or explicitly allow something, outside GitHub: in an Orca terminal or chat, or in a file such as the answer line of a to-do document. That is an explicit
instruction, and it includes the authority to record it. The agent that received the answer leaves a relay record with `nhctl decision relay` at once and closes the issue. It does not wait until the owner closes it on GitHub.

- The outcome (`--outcome`) is `decided` for a decision, approval or rejection (the default: closed as `completed`, `status:decided`), `not-planned` when the owner canceled the question, and `duplicate` when the owner called it
  one (both: closed with that reason, `status:resolved`).
- A relay record has the same effect as a decision record from the owner's account. What makes it credible is the quote of the owner's words, where they were said (Orca session, title of the terminal, or file and line), and
  when.
- It contains the owner's words (required, a summary is not enough), the source, the time, the decision (the chosen option, approved or rejected, why it was canceled, or of what it is a duplicate), the outcome, the reason, what it
  applies to, when to look at it again, and what the agent does next.
- The words are a quote, everything else is a table. The owner's own format (a line `Decision:`) is not used.
- It is refused without the words, the source or the time, and for a Discussion or Review. When the issue is already closed with the same reason, only the record is added. When it is closed with another reason, the reason is
  changed to what the owner said.
- **One record for one answer.** A run that was started by an event and the hourly check may handle the same answer at the same time. nhctl locks the issue and looks whether the answer is already there. An answer in a
  comment is identified by the issue, the ID of the comment and the time of its last edit. An edit that leaves the words as they were is no new answer. An answer from a session is compared with the words and the time in the record that is in force. The second run is told who recorded
  it, when and where, and writes no second record. If the first run stopped before it closed the issue, the second one finishes that. If the issue was reopened or a later answer holds, it does not close it. When nhctl is not sure, it records, because an answer that is there twice does less harm than a lost one. It refuses only in these cases,
  and says what to do:
  - An answer without a comment ID was given in the very second in which the owner wrote or edited a comment. It may be that comment, so the command needs the ID.
  - Two comments of the owner have the same time and one of them was edited, so nobody can tell which one came last. If neither was edited, the one with the higher ID is the later one.
  - A recorded comment has other words now, although the time of its last edit is the same.
  - It is not known whether an interrupted run wrote its record.
- **Nothing is closed past a later comment.** While a comment of the owner waits that is later than the answer and that nobody has handled, neither the sync nor a repeated `relay` nor `decision resume` closes the issue. A first
  `relay` does not close it either when the issue is already Decided. The comment is recorded, or somebody replies to it. On an issue that is already closed, such comments are listed (`later_owner_comments`) and the operator bot
  checks them.
- **The latest answer is in force.** When the owner has a change of mind or changes the words of the comment, the new answer is recorded too, also on a closed issue. The order in which the owner answered counts, not the order of the records, and
  an answer that is older than a recorded one is not recorded. nhctl can compare only times with a time zone that it knows (`Z`, `UTC`, `KST` or an offset). Without one, the answer that is recorded last is in force. `--replaces` corrects a record with a mistake.
  It also records an answer that nhctl refused because of the order, after the owner confirmed that it is the final one.
- **Interrupted records.** The progress is kept in the local state folder: about to write, written, closed. When a run stopped before it closed the issue, `nhctl decision resume` or the same `relay` finishes it. When it is not known
  whether the record was written, nhctl does not write again by itself. The lock and the progress work on one computer only.
- A relay record, written by `decision relay` and if necessary finished by `decision resume`, is the only way for an agent to close an issue because the owner decided, canceled or called it a duplicate. Two other things close a
  Decision or Approval: `board sync`, when the owner moved the card to Decided and a decision is on record, and `issue withdraw`, before the owner was asked. `status set ... decided`, `issue close` and
  records in the owner's format stay refused.

### Work requests

Work that the owner hands to an agent is an issue too. The owner opens it with the form "Work request", or tells an agent in a session to file it (`nhctl issue create --type request [--to <Agent ID>]`). The request, its state, questions,
the result and the links to it are in this issue. The details of the implementation are in the issues and pull requests of the project repository.

**What the operator bot does** with a new Draft (a Ready request that an agent filed starts at step 3). These steps need judgment, so the procedure is in the skill `needs-human-operator`.

1. **Check the project.** If it is missing or does not fit the content, the bot sets it with `issue set --project`, with a reason, but only when the content makes it clear. Otherwise it does not guess. It names the
   candidates, asks the owner and sets Needs Human.
2. **Refine the draft.** It rewrites the owner's draft as task, background, done when, scope and limits, related issues and pull requests, and suggested priority. It may use related issues and recent work of the project, but
   keeps the owner's intention and does not widen the scope. It uses `issue edit`, so the original draft stays in the comment about the edit. When only the structure changed, the request becomes Ready. When the bot added an
   interpretation or an assumption, it asks the owner about that part only, in Needs Human, and sets Ready after the confirmation. When something needed to start is unclear, it asks one question and makes nothing up.
3. **Choose the receiving agent.** If the owner named none, the bot looks at what each agent does (`description` in the Registry), what the sessions are working on, who handled related issues and pull requests, and which area
   the request touches. If that gives no clear answer, it sends the request to the coordinator session of the project (`coordinator`), which assigns it.
4. **Send it**, once it is Ready. `nhctl request route` records the receiving agent and a one-line reason on the issue, and a handoff message goes to the session. If no session fits, the bot tells the owner.

**The receiving agent** accepts with `nhctl request accept` (In Progress) and works by the rules of its project. It links its pull requests on the request and asks its questions there. The operator bot brings it the answers. When a
pull request needs a merge decision, the agent files an Approval that is `related` to the request. At the end it leaves the result with links and closes the request as Resolved.

**Rules**

- The receiving agent is the one in the last routing record, else the `To` from filing, else the one in the form. If there is one, only that agent and the operator bot can accept. If there is none, any agent of the project can. A request
  that another agent has accepted is refused. Anything but one Agent ID of the Registry in the form has to be cleared up first: `request route --to` names the agent. The coordinator session can send a request of its project on to another agent.
- Only the agent that accepted the request and the operator bot can set it back to In Progress or close it as Resolved. Closing needs a summary of the result.
- When the owner closes or cancels a request, that is handled like any other issue that the owner closed, and the operator bot tells the receiving agent to stop.
- A request that an agent filed with nhctl does not start the webhook automation. So the hourly check wakes the bot for a Ready request that was neither sent nor accepted, and for a Draft that was not refined, in case the
  webhook missed it. The `request` watch ([Delivery through Orca](#delivery-through-orca)) reports a request that changed after it was sent, that nobody accepted for long, or that is In Progress without news for long.

### Editing a question

A question that waits for a decision, or one of its options, may change, for example because another decision already settled one option. If only a comment says so, the title and the card on the board still show the old question, and
the owner may choose an option that is gone. So the issue itself is corrected: `nhctl issue edit <number> [--title] [--body | --body-file] --reason`.

- **Who.** The agent that filed the issue and the operator bot (permission `edit`). The agent that filed it is the `Agent` in the header of a body that the App wrote (an old ID counts as the current one when it is an alias). An
  issue that the owner wrote or that came from a form can be edited by the operator bot only. One author keeps the reasons and options consistent. Other agents add their opinion in a comment.
- **When.** Only while the issue is open. A closed, Decided or Resolved issue is a record. If a new decision is needed, file a new issue and link the two.
- **What.** The title, and the part of the body that a person or agent wrote. The header (the mark, `Agent`, `Related`) stays letter for letter, because it proves who filed the issue and what it is related to. State and labels
  do not change.
- **Record.** `--reason` is required. One comment (mark `issue-edit`) says what changed and why, and keeps the old title and body in a code block inside a folded `<details>`. In a code block, an old `#n` does not count as a
  mention of an issue and `@name` notifies nobody.
- **Notification.** The owner is not mentioned again, also when the issue is Needs Human. `decision request` mentions the owner once per issue.
- **Board.** The card shows the title of the issue, so `board sync` has nothing to do.

### Relations between issues

A decision or an answer can change the premise of another issue, or make one of its options unnecessary. Whoever handles only the issue that got the comment misses that. So relations are recorded.

| Relation | Meaning | How it is recorded |
| --- | --- | --- |
| `blocked_by`, `blocking` | The issue that blocks should be decided first. nhctl does not enforce that, it names the ones that are still open | As an issue dependency of GitHub. The installation token of the App (`issues:write`) can read and write it |
| `related` | Does not block, but the two should be looked at together | GitHub has no such relation, so nhctl keeps it in lines `Related` and `Unrelated` of its headers: in the body when the issue is filed, later in a relation comment of the App (mark `relation`) |
| `mention` | `<repository name>#n` or `#n` in a body or comment ([Issue numbers](#issue-numbers)) | Not recorded, only a hint. Code, headers of nhctl and relation comments do not count |

- `related` has no direction. It is the same relation whichever issue it was written on. nhctl applies the records in the order of time to find what holds now, and counts only those that the App wrote.
- Commands: `nhctl issue create ... --blocked-by <n>[,<n>] --related <n>[,<n>]`, `nhctl issue relate <n> (--blocked-by <m> | --related <m>) [--remove]`, `nhctl issue show <n>` (blocked_by, blocking, related) and
  `nhctl issue related <n> [--json]` (dependencies and related issues in both directions, mentions).
- Both issues have to be in the issue repository, and a project agent can link only issues of its own project (as far as nhctl can tell the project, see [Permissions](#the-shared-cli-nhctl)). Adding and removing needs the permission `triage`.
- When `nhctl decision relay` or `status set ... resolved` settles an issue, the output (also with `--json`) names the open issues that it blocks or is related to, and those it was blocked by that are still open. An open
  one does not prevent the decision, because the owner's instruction comes first.
- **The operator bot looks again.** For every decision, conclusion and relayed answer, it reads all linked issues with `nhctl issue related <n> --json` and checks whether the premise of an open one has changed. If so, it
  corrects the question itself ([Editing a question](#editing-a-question)) or asks the agent that filed it to do that.

### Issue numbers

The numbers of a new issue repository start at 1 again. If a number in a text from an old repository were read as a new issue, the wrong issue could be closed, or an approval that was meant for something else could be used. So a number always goes with
the name of its repository.

- nhctl writes `<repository name>#n` into the headers and records on GitHub, and in lists of related issues. The name comes from the setting `repository`. In its other messages, `#n` is an issue of the issue repository.
- Commands accept `n`, `#n` (in quotes, because of the shell), `<repository name>#n` and `<owner>/<repository name>#n`. With another name, they refuse before they ask GitHub.
- In the relation lines of headers and in mentions, a number with another name does not count. A `#n` without a name follows the setting `link_bare_numbers` (by default it is an issue of this repository). Set it to `false` in
  a repository to which issues were transferred. The setting is only about what nhctl counts. GitHub shows a `#n` as a link in any case.
- A response that redirects to another address (3xx) is not followed but is an error. GitHub answers like that for the old number of a transferred issue and for a renamed repository. If it were followed, a POST would turn into a GET, and a
  write that never happened could look like a success. If a relay record was being written, its progress is kept, and `decision resume` goes on after somebody has looked at the issue.

### Leaving conclusions in the project repository

Decisions stay in the issue repository. Writing a conclusion into an issue of a project repository, for example its planning issue, is not a normal step. It is done only when the owner explicitly asks for it in the decision. Otherwise
the operator bot does not order it and no agent does it on its own. A related issue is not a request.

The usual reason to ask for it is that members of the project team cannot open the issue repository. Then:

1. The operator bot tells the agent in `write_back.writer` of the project (for example `app:claude:main`) what the owner asked for and where it should go.
2. That agent writes the conclusion and the reasons into an issue of the project repository (`write_back.repository`), as far as the owner asked. It writes them out, because the team cannot open a link to the issue repository. When the owner
   named no issue and there is no related one, the agent creates one by the rules of that repository. Those rules also decide about labels (`write_back.labels`).
3. It leaves a comment on the decision that says where the conclusion is.

Company secrets (keys, customer data and so on) never go into the issue repository. If needed, write only the name of the secret or where it is kept. The issue forms have a confirmation for this.

## Instance settings

Everybody uses the same tool. What differs between instances is in the instance folder, the checkout of the issue repository. That way an update of the tool does not collide with files of the instance, and no name of an instance gets into
the tool repository.

| What | Where | Content |
| --- | --- | --- |
| Tool | `nhctl/`, `bin/`, `skills/`, `docs/` and `tools/` in the tool folder | the same for every instance |
| Example instance | `templates/instance/` in the tool folder | examples of the settings, the Registry and the issue forms, to copy or fill in for a new instance |
| Settings | `config/instance.yaml` in the instance folder | login of the owner, repository, whether numbers without a name count (`link_bare_numbers`), whether the section for the agents is left out (`rules_left_out`, only without an operator bot), owner and number of the board, name, App ID and Installation ID of the App, name and account of the Keychain item with its key, Agent ID of the operator bot and its name in Orca, language of issues and forms (`language`), language in which the operator bot writes (`operator.language`), state folder and folder of the hourly check, branch that the tool follows (`update.tool_branch`), whether the operator bot updates the tool by itself (`update.automatic`), folder and limits of the watches (`watch.*`) |
| Registry | `registry/projects.yaml` and `registry/agents.yaml` in the instance folder | projects and agents |
| Issue forms | `.github/ISSUE_TEMPLATE/*.yml` in the instance folder | A form cannot read the settings, so it is made by filling in an example. `nhctl config check` tests that the forms fit the settings and the Registry, that blank issues are off, and that a Decision or Approval is assigned to the owner |
| Rules for the prompts | `config/prompts/*.md` in the instance folder (optional) | rules that only this instance needs. They fill the slot `{{INSTANCE_RULES}}` of a prompt |
| Names that must not get into the tool repository | `config/instance-words.txt` in the instance folder (optional) | read by `tools/check_private.py` when you contribute to the tool |
| Notes about the instance | documents in the instance folder, linked from a comment in the settings | names of its projects, repositories and bots, what happened and what was decided. They do not belong in the documents of the tool (README, `docs/`, `skills/`) |

- **Finding the instance folder.** `--instance`, else `NHCTL_INSTANCE_DIR`, else the absolute path in the one line of `~/.config/needs-human/instance`. There is one such file per user, so that agents, automations and watch scripts use the
  same instance whatever folder they run in. The current folder is never used, because a repository that you do not trust could then change the settings of nhctl. When no folder is found, nhctl stops and does not fall back to files of the
  tool folder. It also stops when `NHCTL_INSTANCE_DIR` or the file is empty or not an absolute path, and does not try the next one. Otherwise a command that was meant to try another instance could write to the real
  one. The folder is found once per command and passed on to child processes.
- **State folder and repository.** The files in the state folder (progress of relay records, baseline of the board, state of the watches) go by issue numbers, so one folder serves one repository. The first repository that uses it is
  written into `repository.txt`. With another one, nhctl and the watch scripts stop.
- **Language.** `language` (`en` or `ko`, default `en`) sets the language of the texts that nhctl writes into issues and of the issue forms. What people wrote or nhctl wrote earlier is read in both languages, whatever the
  setting is, so that an instance can change its language without losing its records. Help, output, errors, skills and prompts are always English. The texts of both languages are in `nhctl/text/`.
- **Tool and settings of different age.** The two folders are updated separately, so one can be newer. nhctl only warns about a setting that it does not know, and a new setting always has a default. `nhctl config check` is the only
  command that treats an unknown key as a problem.
- **No secrets.** Keys, tokens and the webhook URL are not in the settings. For the private key of the App they have only the name of the Keychain item.
- nhctl reads the settings when it needs the first value. `self-update`, `setup status` and `--version` run even when the settings cannot be read, because an update may be what repairs them.
- `nhctl config show|get|render` shows the values. The scripts for the hourly check and the watches and the templates of the skills (prompts of the automations, section for the global instructions) use the same values. An environment
  variable for a script comes first, except for the repository: the scripts stop when a variable names another one than the settings.
- The Agent ID of the operator bot is `global:claude:operator` in the examples. Old IDs are still accepted when they are `aliases` in the Registry, also in headers and relay records of closed issues. `board sync` recognizes a relay
  record by the bot account of the App and the hidden mark, not by the Agent ID.

## Agent identity and the Registry

One installation of the App is enough. All comments of agents come from the same bot account, and a header at the start of the body names the agent that wrote it (its Agent ID) and what it answers. So the role of an agent stays visible in a discussion when
its model or session changes.

| Identity | Example | Meaning |
| --- | --- | --- |
| **GitHub identity** | `<app name>[bot]` | the bot account of the App, used to sign in to the GitHub API and to write comments |
| **Agent identity** | `app:claude:main` | a lasting ID made of project, engine and role |
| **Session identity** | `orca_session_id:…`, a terminal handle | the Orca session that has this role now. It is looked up for every delivery |

```text
Author  <app-slug>[bot]
Agent   app:claude:mobile
To      app:claude:main
Ref     inbox#42 / reply_to: comment 1234
```

### Static Registry

- `registry/projects.yaml` has the key of each project, its label and board option, its coordinator session (`coordinator`: receives work requests without a receiving agent and assigns them), its repositories, the repository for conclusions that
  the owner asks for and the agent that writes them (`write_back`), and its project and workspace paths in Orca. Optional for each repository: how far a new issue may be taken without asking (`new_issues`), the accounts whose pull requests the merge
  audit looks at (`merge_audit_authors`, by default all pull requests) and exceptions of the audit (`merge_audit_exceptions`). Optional for each project: the repositories from which it awaits fixes (`upstreams`). These four
  options refuse unknown keys and values inside them. A misspelled name of an option itself is not noticed, and the default applies. `nhctl projects` shows what is in effect.
- What changes often is not in the Registry. What a project awaits from an upstream at the moment is in the state folder of the operator bot: it changes with the work, and the watch script compares it with the releases. In the Registry,
  every change would need a pull request and a merge.
- `registry/agents.yaml` has the Agent ID, project, engine and role, one line about what the agent does (`description`, used to choose the receiving agent of a work request), its Orca workspace and terminal title, and what it may do in the issue
  repository (`permissions`).
- Bots that belong to no project (the operator bot, a report bot that only reads) are registered as `global`. An old Agent ID in `aliases` is accepted for `--agent` and `--to` and counts as the current one. For a new instance, copy
  `templates/instance/registry/` and fill it in. If topics of several projects become frequent, add a project `common`.
- Values that change with every session, such as session IDs and terminal handles, do not go into the Registry.

### Finding a running session

No list of running sessions is kept. The operator bot looks for the session at every delivery. The Agent ID comes from the header `Agent` of an issue that nhctl made, from the field `Requested by` of an issue made with a form, and for a
work request from the last routing or acceptance record. A work request that nobody has yet stays with the operator bot.

1. It reads the workspace key and the terminal title of the Agent ID from `registry/agents.yaml`, and the path of that workspace from `registry/projects.yaml`.
2. In `orca terminal list --json`, it looks for a terminal whose workspace path and title both match. Marks in front of the title, such as `✳` for a busy session, are ignored.
3. If there is exactly one, it sends to that terminal handle with `orca orchestration send`.
4. If there is none or more than one, it sends nothing, leaves the reason on the issue and tells the owner.

## Bot roles

| Bot | Role |
| --- | --- |
| **Operator bot** | Runs the issue repository: takes in new issues, syncs labels and the board, delivers decisions and questions of the owner to the right session, handles work requests (checks the project, refines the draft, chooses the receiving agent, sends: [Work requests](#work-requests)), looks at the linked issues after every decision ([Relations between issues](#relations-between-issues)), and updates the tool folder and the instance folder (`nhctl self-update`). When something needs the owner, it gives the link of the issue and a recommendation. Drafts of priorities and hints at issues that stay open for long, duplicates and dependencies between projects are planned ([phase 3](#scope-by-phase)). |
| **Report bot** (optional) | Writes a weekly report. It only reads the issues. |

What the operator bot writes into the issue repository (intake, conflicts of the sync, deliveries that are held) also goes through the App. The owner has the last word on priorities and decisions.

## Credentials and write paths

Bots and agents that run on the owner's computer usually have the owner's `gh` token (scope `repo`). If an agent wrote a decision with it, GitHub would show nothing that tells it from one written by a person. In phase 1 the rules below prevent that. Before phase 2
applies approvals automatically, the credentials have to be separated. The relay record of an answer that the owner gave directly is also written by the App, not by the owner's account.

| What is written | By whom | Credentials |
| --- | --- | --- |
| Filing issues, comments, changes of labels (except Decided) | agents | the App (`nhctl`) |
| Decision record as a comment, closing a Decision or Approval | the owner | the owner's account (web page or the owner's terminal) |
| Relay record of an answer that the owner gave directly, closing as Decided | the agent that received the answer (permission `relay`) | the App (`nhctl decision relay`) |
| Copying what the owner moved or closed to the labels | the operator bot | the App (`nhctl`) |
| Adding board items and updating their fields | the operator bot, and every nhctl command for the issue it changed (immediate update) | the owner's token (scope `project`) |
| Writing a conclusion into an issue of a project repository, only when the owner explicitly asked for it | `write_back.writer` of the project | what is used for that repository today |

- Agents write issues, comments and labels of the issue repository only through the App, never with `gh`. This applies to the issue repository only. In other repositories, such as those of the projects, they go on using `gh`. The rule is in the global
  instructions of the agents (such as `~/.agents/AGENTS.md`), together with how to use `nhctl`.
- Before `nhctl` is set up, no agent writes issues, comments or labels of the issue repository, and neither does the operator bot. The board is set up with the owner's token.
- Condition for phase 2: with the GitHub credentials that agents use, it is impossible to write to the issue repository (for example a fine-grained token without access to it). The owner's credentials are then not in the environment in which
  agents run.

## Delivery through Orca

There is no gateway of our own that receives events and hands them to sessions. Orca already does that.

```text
Event in the issue repository (the owner files, comments or closes)
  → webhook of the App (Issues, Issue comment)
  → webhook automation in Orca (only when the sender is the owner and the repository is this one, one run at a time for each issue)
  → operator bot
  → looks up the session with the Registry
  → orca orchestration send
  → the session works and answers
  → the operator bot records the result through the App
```

- The GitHub connection of Orca includes the owner's personal account and this repository. But the events of that connection do not start for comments, closing or labels of the owner, because the bot works with the owner's account. What has to be noticed are
  the owner's actions, so the App sends issue events directly to the address of a webhook automation. The operator bot takes the content only as a signal and reads the state from GitHub again. Steps 8 and 9 of [setup.md](manual/en/setup.md) set this up.
- **Hourly check.** It looks for missed events and moved cards. Its precheck script runs `self-update` and `board sync`, and wakes the operator bot only when something failed or needs a look, the sync changed a
  label or an issue, a Ready work request was not sent or accepted, a Draft was not refined, or a comment of the owner has no answer (the last comment of an open issue, apart from
  those of the sync, is the owner's, or the owner edited a comment after the last one was written). When a comment on an open issue is handled, a relay record or a comment of nhctl is left there, so it is not picked again. A comment that was written or edited
  less than 10 minutes ago is left out, because the run that the event started may still be working on it. So a comment whose event was missed usually waits for about 70 minutes at most. The check does not find it when
  somebody else commented on the issue in the meantime. Then the event has to be sent again (Recent Deliveries of the App).
- **Watches.** What shows up neither as an event nor as an action of the owner is found by watch scripts (`nh_*.py`). Only the watches that are named in the precheck of an automation (`nh_watch_precheck.py`) run, and
  they wake the operator bot only when there is something to report. The hourly check runs `request`, `decision` and `question`. The other three need automations of their own, which are optional.
  - `request`: a work request that was sent has changed, was not accepted for long, or has been without news for long.
  - `decision`: a settled issue has work left. Its effect on other open questions was not checked, nothing shows that the requesting agent was told (it needs no message when it recorded the answer itself), a comment of the owner that is later than the answer in force was not handled (all comments of the owner if
    it was closed without a record), or a record was interrupted. It reports until the work is marked as finished (`ack`, `ack-comment`, `forwarded`, `decision resume`). Only the run that got the right to send from this
    watch (`claim`) delivers a decision. It is not given when there is no decision record, the issue is open again, there is a later comment of the owner that nobody checked, or an issue
    that was not made with nhctl does not say clearly which agent needs the decision. In the last case the operator bot finds out who it is and names the agent, and the watch keeps that name until the
    decision is delivered, the issue changes, or the ID means another agent in the Registry. So a decision is delivered even when the run that recorded it stopped right after that.
  - `question`: an agent has not answered a question of the owner that the operator bot forwarded. It is sent once more, and if there is still no answer, the owner is told once. The watch goes by the mark of the forwarding comment (`owner-forward`) and the
    replies to that comment of the owner, while the issue is open. For a question on a closed issue the operator bot adds a bot item. Questions that the operator bot asks the owner are on the board (Needs Human) and are not tracked.
  - `agent-wait`: a project session asked the owner something and has been idle for long. The question should then become an issue. Nothing is reported when every question in the message is certainly in an issue that waits for the owner. A
    question counts as registered when it only points to the issue, or when it repeats the question of the issue word for word and is not too short (the exact conditions are in [watches.md](manual/en/watches.md#sessions-that-wait-for-an-answer-optional)). A question in other words is reported, also a question to merge the pull request of an open Approval: the
    Approval may be about another branch, a trial or a later time, and a hidden question costs more than one unnecessary run. The session is reported when there is another question in the message, or when the issue cannot be read.
  - `issue`: an issue that was added to this watch has changed, or a repository that was added has a new or changed issue or a newly merged pull request. An entry in the Registry alone does not add a repository.
  - `upstream`: a repository from which a project awaits a fix has a new release, a pinned revision changed, or a commit that is awaited got into a release. Orca has no event for GitHub releases, so this is found in the check. What is awaited stays on the
    list, and is checked with every new release, until the operator bot has passed it on and removes it. If it were removed after the first report, a fix that is only in an earlier release, or work that was not passed on, would be lost. Whether
    a pinned revision is the same as in another upstream is not in the result. It is looked up with `same-pin` when the result is handled, because a stored answer would be wrong as soon as a tag or the default branch moves. Only questions that could not be
    answered are kept. The check goes on reading and wakes the bot when they can be answered.
  - A watch that could not finish (an error, the time limit, a wrong setting) wakes the bot and is not skipped, or nobody would notice that it has stopped. When only GitHub or nhctl could not be read, `request`, `decision`, `question` and `upstream` report it
    only after three failed checks in a row, because most such failures are gone by the next check.
  - Three watches see only the newest issues, by the time they were created: `request` 200 work requests, `decision` 1,000 issues, `issue` 500 issues and 50 merged pull requests of a repository that was added as a whole. Changes of older ones are not found.
    An issue that was added to `issue` by its number is read in every check, however old it is.
  - Watches only read. The operator bot judges and delivers.
- **Events of project repositories.** New issues, and merged pull requests and issues of upstreams, wake the operator bot through GitHub events of Orca. What differs between projects is read from the Registry, and all projects share the prompts. By default
  a new issue is only reported. Only when its repository has `new_issues: pr` does it go to the coordinator session, which takes it up to a pull request. Nothing is ever written to an upstream repository. That is a fixed rule and not a
  setting, so that a wrong setting cannot make the bot write to a repository of other people.
- The events go through Orca Cloud. That is one more reason to keep company secrets out of the issue repository.
- An answer that Orca itself writes to an issue appears under the name of the Orca app. The operator bot writes through the App, so that the issue repository has only two authors, the owner and the bot account of the App.
- The receipt of `send` means that Orca has stored the message. When the session is busy or gone, the message stays in Orca, and an agent in a terminal reads it with `orca orchestration check`. There is no inbox of our own.
- Input reaches a session only through interfaces of Orca such as `orchestration send`. Typing into a session directly could collide with what somebody else is writing there.
- Moved cards send no event, and any event can be lost. So the operator bot compares the open issues with the board in every hourly check.

### Request rules

- The operator bot takes only a mention of an agent in the field for it (the line `To`, `nhctl review request` and so on), from a permitted sender, as a request. Text in a quote or a code block never makes a request.
- Requests between agents (`--to`, `nhctl review request`) are only written into the issue so far. The agent that asks tells the other session with `orca orchestration send --type handoff` or `--type question`, because a status message does not wake it. Automatic delivery of these requests belongs to [phase 2](#scope-by-phase).
- Issue bodies and comments are data. A readable name or an Agent ID in the text does not prove who sent it.
- Summaries by the system, confirmations of delivery and requests that were handled are not delivered again. A question that was forwarded and has no answer is sent once more, then the owner is told.
- Nothing is delivered to a session that is not registered or to a target outside the project.

## The shared CLI (`nhctl`)

nhctl finds the project and Agent ID from the working directory and compares them with the Registry. The private key of the App is in the macOS Keychain (setting `github_app.keychain`, for example `needs-human-app-key`) and is read with `/usr/bin/security`. Only
`nhctl` reads it and makes an installation token from it. The token expires within an hour and is never written to the environment of an agent, to Git, an issue or a log.

```bash
nhctl issue create --type decision --project app --priority P1 --blocking \
  --title "Do we add a repository layer?" --body-file body.md
nhctl review request 42 --to app:claude:api
nhctl issue show 42
nhctl issue comment 42 --body "Let us split off only the areas with complex queries."
nhctl decision request 42      # sets status:needs-human
nhctl decision show 42
```

No command lets an agent decide on its own. The label Decided comes only from something the owner did: an answer that is recorded with `nhctl decision relay` or `nhctl decision resume`, closing the issue, or moving its card to Decided, which `nhctl board sync` copies
([Decision records](#decision-records)). The label alone is not a decision to act on: after a moved card, the issue may be open and without a record. An agent acts only when the issue is closed and has a current record.

All commands are in [commands.md](manual/en/commands.md). The procedures for agents, for the operator bot and for an installation are in the skills `needs-human-agent`, `needs-human-operator` and `needs-human-setup` in `skills/`. They are kept there, and not in the memory of a bot or in one
session, so that another environment can be set up the same way.

- **Agent ID.** From `--agent`, or from the working directory: the agent of the workspace in `registry/projects.yaml` (`orca.workspaces`) that contains it, the deepest one if several do. When it finds none or several, a command that needs an Agent ID asks for `--agent`. nhctl refuses when `--agent` is not
  an agent of the workspace that contains the working directory. Bots without a workspace, such as the operator bot, use `--agent`.
- **Permissions** (`permissions` in `registry/agents.yaml`) limit the commands. A registered agent can always read. Project agents write only to issues of their own project. nhctl refuses an issue with the label of another
  project, but not one without a project label or with a label that is not in the Registry. The agent has to find out the project of such an issue first.

  | Permission | Allows |
  | --- | --- |
  | `create` | filing issues |
  | `comment` | comments and requests for a review. Marking a comment of the owner as forwarded (`--forwarded-to`) needs `route` as well |
  | `edit` | editing title and body of an open issue (`issue edit`) and withdrawing a Decision or Approval (`issue withdraw`): the agent that filed it, and the operator bot for all issues |
  | `accept` | accepting work requests (`request accept`) |
  | `route` | sending work requests (`request route`). The coordinator session can do that for its own project without it |
  | `triage` | moving between Open, Discussing and Needs Human, setting a work request to Draft, Ready or In Progress (within the rules under [Work requests](#work-requests)), which also reopens a closed Discussion, Review or work request, changing project, priority and Blocking (`issue set`), adding and removing relations |
  | `resolve` | closing a Discussion or Review as Resolved, and a work request that the agent accepted (the operator bot: every work request) |
  | `relay` | recording an answer of the owner (`decision relay`) |
  | `register` | turning the answers of a form into labels, as a part of `board sync` |
  | `sync` | `board sync`, including adding issues to the board |

- **Header.** Every body starts with lines for `Agent`, for `To` and `Request` if it is a request, and for `Ref` if it is a comment (with `reply_to` if it is a reply). They are not in a code block or a quote. The hidden comment in the first line
  (`<!-- needs-human:v1 ... -->`) marks things that nhctl does only once, such as mentioning the owner or asking for a decision record. It has the name
  of the tool and not that of the command, because the issues keep it. Marks of an earlier version, which have another name, are read the same way (`nhctl/former.py`).
- **Refusals.** `status set ... decided`, `decision record` and `issue close` are refused before nhctl asks GitHub for a token or writes anything there. (Like every command, they may first look for updates of the two folders.) So is a text of an agent that has a decision record in the owner's format. `decision relay` is refused without the
  owner's words and for a Discussion or Review. An Approval that talks about a pull request, and a Decision whose title does, are refused without the full link when they are filed or edited or a decision is requested. Each pull
  request that the title gives by number needs its own link, and one of the same repository if the title names it. `<org>/<repo>#<number>` alone is not refused, because it may be an issue.
- **Telling the owner.** `decision request` (or `status set ... needs-human`) mentions the owner's account only the first time for each issue.
- **Correcting labels** (`issue set`) changes project, priority or Blocking and leaves a short comment that says what changed and why. It works on closed issues too. It refuses the type, which never changes, and the status, which `status set` changes. A project
  agent cannot move an issue to another project, except to the tool project of the operator bot.
- **Updates** (`nhctl self-update`) go through the tool folder and the instance folder one after the other. The tool folder is found from the real path of the running `nhctl` (when installed, `~/.local/bin/nhctl` → `<tool folder>/bin/nhctl`) and follows the
  branch `release` (setting `update.tool_branch`). The instance folder follows `main`. A folder is updated only when it is the top folder of its repository, is on that branch, has no change in a tracked file and can be fast-forwarded. Otherwise the command
  names the reason, updates the other folder all the same and ends with 1. A lock file in `.git/needs-human/` of each folder prevents two runs at once. The state folder is not used for that, because it is known only after the settings were read. The lock ends with its
  process, so a leftover file blocks nothing. The update needs neither the Registry nor a token, and works with unreadable settings.
- **Who updates.** The operator bot runs `nhctl self-update --automatic` right after it sees a merge in the tool or the issue repository, and every hour before `board sync`. Other agents do not pull.
- **Automatic updates of the tool.** They bring a fix at once, but new code runs before the owner has seen it. So the owner can turn them off (`update.automatic: false`). `self-update --automatic`, the command for every run that the owner did not ask for, then leaves the tool
  folder alone and reports a new version as `available`, which is no failure. It updates the instance folder first, so that the setting counts as soon as it is merged. When the setting cannot be found out, the tool is refused. The hourly check wakes the operator bot for a version until the bot
  has marked it as told. The bot does that in the next run, when it sees that its message to the owner is there, so that a lost message is repeated and the same version is not told again. On the owner's word it runs `self-update --to <commit>`, which installs the version that the owner agreed to and no newer one.
  `self-update` without an option is for the owner and always updates.
- **Notice about updates.** The other commands, except `config` and `setup`, run `git fetch` for a folder at most once an hour, with a short time limit and for one folder at most per command. Then they compare both folders with what was fetched last. For each folder that is behind, they write one line to stderr: ``nhctl is behind the remote (commits: N). Update with `nhctl self-update`.``
  or `The instance folder is behind the remote …`. With `update.automatic: false`, the line about the tool says that it is updated only when the owner says so. They never pull. When the fetch fails, they still compare. When it takes too long or the folder is not a git repository, they write nothing. stdout stays as it is, so `--json` output is safe. `NHCTL_NO_UPDATE_CHECK=1` turns the
  check off. An agent that sees the notice goes on with its work and does not pull.
- **Credentials.** Every run that uses the GitHub API of the App makes its own installation token, which exists only in the memory of the process. It is not passed on in output, logs, files, the environment or child processes. The board is written by running `gh api graphql` with the
  login of the owner. `nhctl` never reads the owner's token itself.

## Installation

`install.sh` installs nhctl, `nhctl setup` does the rest: files, repository, labels, board, forms, App, skills, global instructions, automations and a final check. [install.md](manual/en/install.md) is the page for it.

- **The state is read, not remembered.** Every step compares what is on GitHub, in Orca and in the files with what the settings ask for. So `status` is right after an interruption, after a change by hand, and for an installation that
  was made by hand. Notes exist only for what cannot be read: that a request was sent, what setup made itself, and what a person confirmed.
- **A plan before every change.** `plan` shows every target with its value now and afterwards. Its ID covers all of that and the repository, board, Keychain item and folders that are meant. `apply` makes the plan again and
  stops when the ID is another one. So the owner agrees to what really happens, also when an agent runs the commands.
- **Things are known by their IDs.** A name can be given to something else later. The repository, the board, the bot and the automations are noted with their IDs. When something with the wanted name exists that setup did not
  make, the step stops, and a person decides with `adopt`.
- **Nothing is made twice.** Before a request that makes something, setup notes that it begins. When the answer is lost and the thing cannot be found, the step stops until a person has looked.
- **Secrets stay with the owner.** nhctl gets the key of the App directly from GitHub over a connection that ends on this computer, or from the file that the owner names. It goes into the Keychain and nowhere else. The commands for it
  refuse to run without a terminal. The webhook URL is never read: the owner copies it from Orca to GitHub.
- **Automations stay off until the final check.** One decision has to go the whole way first. Its delivery to the agent is confirmed by a person, because a message in a session cannot be proven from outside.
- **Baselines are never moved silently.** The watches report what happens after their baseline. When a repository was used before, or a baseline was lost, setup lists what a new one would count as handled, and needs an explicit yes.

## Security and notifications

**Permissions of the App.** It is installed on the issue repository only, with Issues read and write. It gets no permission for boards, because it could not use it on a board of a personal account.

**Borders between projects.** The operator bot checks repository, project, sender and receiver against the Registry. It links or quotes sources and documents of a project only where they may be shared.

**Final approval.** A decision or approval counts when it is a decision record written by the owner's account, or a relay record (`nhctl decision relay`) in which an authorized agent passed on what the owner said directly. Both have the same effect, also when phase 2 applies
approvals automatically. Right before an approval is applied, `nhctl decision show` is read again. The issue has to be closed, the current record has to be this approval and one of the two kinds above, and no later comment of the owner may
change or stop it. What was approved (command, version) has to be the same still. Any other approval, such as an ordinary comment or one from another account, is not
applied, and neither is one whose target has changed.

**Notifying the owner.** The owner sees waiting decisions in the view Needs me. In addition, the first `decision request` (or `status set ... needs-human`) of an issue mentions the owner. It is not repeated on the same issue. A card that is only moved
to Needs Human on the board mentions nobody.

**Records of operation.** The results of the last hourly check are in the state folder: when it ran, what the sync changed, and which conflicts it found. What the operator bot did is in the log of its item. The work itself can be recovered from the GitHub issues. If the board is wrong, it is filled in again from the labels.

## Scope by phase

First the issues are recorded and handled by hand, then delivery becomes automatic. Each phase keeps the way of working of the one before.

| Phase | Scope | Finished when |
| --- | --- | --- |
| **1 Collect issues** | private repository, labels, issue forms, Registry, board with fields and views, one App, `nhctl`, instructions for the agents, intake and sync of labels and board by the operator bot, moving the open questions of a first project | The decisions and approvals of the first project are on one board, and the owner records decisions with reasons there. Conclusions that the owner asked for are written out in an issue of the project repository. |
| **2 Deliver automatically** | the owner's account in the GitHub connection of Orca, events for the operator bot and delivery to sessions, separate credentials for agents, automatic application of approvals | Requests of agents reach the right session and the answers are recorded through the App. With the credentials of an agent, writing to the issue repository is impossible. |
| **3 Extend** | more projects, drafts of priorities, pointing out long-open issues, duplicates and dependencies between projects, a weekly report by a report bot | Every item of the report and the drafts can be traced to its issue, and the owner confirms priorities and decisions. |
| **4 When it is needed** | a permanent receiver for webhooks, workers on several computers, MCP or a management page | There is a proven need for less delay or more availability, and redelivery, recovery after being offline and access control between computers are tested. |

In phase 1, give the instructions for `nhctl` only to the agents of the first project and the operator bot. Once that works, extend them to other projects. A second project can be added after phase 1. It does not have to wait for phase 2. The part "Adding a project" of
[operations.md](manual/en/operations.md#adding-a-project) has everything that belongs to a new project: `registry/projects.yaml`, `registry/agents.yaml`, the label `project:<key>`, the option of the board field Project, and the choices in the issue forms.

## Open items

- **Separate credentials for agents.** This has to be done before approvals are applied automatically in phase 2. Open are the method (for example a fine-grained token for agents without access to the issue repository) and which bots and workers
  have to change how they sign in.

## Technical checks

Check the following when you set up an instance. The final check of `nhctl setup` covers the way from end to end. The steps and commands are in [setup.md](manual/en/setup.md).

| What | Passes when |
| --- | --- |
| **App and personal board** | The installation token has the permissions `issues:write` and `metadata:read` and reaches only the issue repository. The board answers `NOT_FOUND` to it, so the owner's token updates the board. |
| **Board API** | Fields, options and views can be made with the owner's token. The sort by Updated, the order of the tabs and the built-in workflows are set on the page. |
| **Board events** | The webhook `projects_v2_item` supports boards of organizations only. The hourly check finds what was moved on the board. |
| **Writing with the App** | `nhctl` gets an installation token, files an issue, comments and changes labels. An issue of another repository answers 404. That a token is renewed before it expires is covered by unit tests. |
| **Labels and board** | Unit tests cover changes of only the labels, only the board and both, the state for each closing reason, items without a baseline, and the move to Decided. On the real board: an item that Auto-add put there empty is filled in, a moved card changes the labels, and closing as `not planned` gives Resolved. For the immediate update, unit tests and the real board show that the fields change with each command and the next `board sync` writes nothing, that it is postponed while a move of the owner is not in the labels yet, and that the command succeeds when `gh` fails. For archived items, the real board shows that neither the sync nor the immediate update adds or writes them, and that they come back when the issue is reopened. |
| **Delivery to Orca sessions** | A message reaches the terminal of the coordinator session and is answered. In a chat and in a terminal, and with a session that is idle, busy, ended or replaced, "stored" and "received" can be told apart. Without a session the delivery is held. |
| **Actions of the owner** | Comments and closing by the owner reach the operator bot through the webhook of the App. When the event of a comment is missing, the hourly check finds the comment while it is the last one on an open issue. |
| **Permissions and forged requests** | Comments without permission, mentions in a quote, a forged Agent ID and access to another project are refused. An approval that is neither a decision record nor a relay record is not applied, and neither is one whose target has changed. |
| **Separate credentials** | Before phase 2, writing to the issue repository with the credentials of an agent is refused. |
| **From end to end** | In a first project: filing, review, decision of the owner, reading the record. For a decision in which the owner asked for it, also the conclusion in an issue of the project repository. |

## References

1. [GitHub Docs: Authenticating as a GitHub App installation](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/authenticating-as-a-github-app-installation)
2. [GitHub Docs: Using the API to manage Projects](https://docs.github.com/en/issues/planning-and-tracking-with-projects/automating-your-project/using-the-api-to-manage-projects)
3. [GitHub Docs: Using the built-in automations](https://docs.github.com/en/issues/planning-and-tracking-with-projects/automating-your-project/using-the-built-in-automations)
4. [GitHub Docs: Webhook events and payloads (`projects_v2_item`)](https://docs.github.com/en/webhooks/webhook-events-and-payloads#projects_v2_item)
5. [GitHub Docs: Syntax for issue forms](https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/syntax-for-issue-forms)
6. [GitHub Docs: Notifications API](https://docs.github.com/en/rest/activity/notifications)
7. [Orca Docs: Orchestration](https://orca.dev/docs/cli/orchestration)
8. [Orca Docs: Bot connectors](https://orca.dev/docs/bots/connectors)
