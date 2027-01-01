---
name: needs-human-agent
description: >-
  Use when a choice (Decision) or an action (Approval) needs the owner: file it as a needs-human issue with nhctl, answer the
  owner's questions on the issue, record an answer that the owner gave in a session, a chat or a file (decision relay), and
  accept, carry out and report on work that the owner handed out (Request). For the agents of the projects that use needs-human and
  for their coordinator sessions. Not for ordinary issues and pull requests of a project repository, and not for operating
  needs-human (board sync, forwarding decisions).
---

# needs-human for agents

needs-human collects the decisions, reviews and approvals that several projects need from their owner, and the work that the owner
hands out, in one private GitHub repository (the issue repository). A project agent files what needs the owner's judgment there and
does what the owner answers. It accepts work requests, carries them out and records the result. Board sync, forwarding decisions
and assigning work requests are the job of the operator bot (skill `needs-human-operator`).

The design and its rules are in `docs/design.md` of the tool folder (`nhctl config get paths.tool_dir`), and the commands in
`docs/manual/en/commands.md`. If this skill says something else, those documents are right.

Write an issue number as `<repository name>#<number>`. The repository name is the second part of `owner/name`, as printed by
`nhctl config get repository`. A number with another name is not an issue of this repository, so nhctl refuses it. Do not take off
the name and run the command again.

**Language.** Write titles, bodies and comments in the language of `nhctl config get operator.language`. Some fixed text follows another
setting, `nhctl config get language`, because nhctl and scripts look for it: `Conclusion: …`, "Waiting for an answer in …" and the word for
a merge in the title of a merge Approval. The two settings can differ. This skill quotes the fixed text in English. The needs-human section of the
global instructions (`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md` or a file that they take in) has it as your instance uses it. Copy it from there. What nhctl prints is always English.

## Before you start

1. Check in the needs-human section of your instructions that it applies to you, or the owner has told you in this session to use needs-human for this project. If not, do not write to needs-human.
2. Run `nhctl whoami` in your working folder to see your Agent ID and what you may do. If you are outside the registered workspaces or you are a bot, give
   `--agent <ID>`. `nhctl agents` lists the IDs. They are in `registry/agents.yaml` of the instance folder (`nhctl config get paths.instance_dir`),
   next to `registry/projects.yaml`. Never write under the ID of another agent.
3. If you are the coordinator session of a project, also read [references/coordinator.md](references/coordinator.md).

## What to file

| File it | Do not file it |
| --- | --- |
| **Decision**: a technical, product or policy choice that the owner has to make | Implementation tasks and bugs. They belong in the issues of the project repository |
| **Approval**: permission for one particular action, such as a deployment, a migration, a write to production or a post outside | What you may decide yourself, and what the owner already answered |
| **Discussion** or **Review**: agents need to agree on something, or one should review something | Secrets (keys, customer data, account values). If you need to, write only the name and where it is kept |
| **Request**: the owner gives you work in a session and tells you to register it (see "Work requests") | Work that the owner did not ask for, and work that agents divide among themselves |

- If the same question is already open, add a comment there instead of filing a new issue. Look first:
  `nhctl issue list --project <key> --state open --limit 0`.
- An Approval asks for one action. If the target, the command or the version changes, the earlier approval no longer counts. File a new
  Approval and link the old one with `--related`. A decided issue takes no second request.
- If the owner has to do something after the approval (MFA, typing a confirmation, a login), write that step and its command into the
  body of the Approval. Do not file a step again that an approved issue already has. Just tell the owner in the session. If no
  approved or open issue has the step, file an Approval for it and link it to the approved issue with `--related`.
- Issues about needs-human itself (nhctl and decisions about it, smoke tests, tests of permissions, rules for operating it) belong to
  the tool project. The global instructions name its key. In `nhctl projects` it is the project whose coordinator is the operator bot.
  Only the operator bot can create issues there. File yours under your own project, finish it (with the decision request, if it needs one) and
  then move it with `nhctl issue set <number> --project <key of the tool project> --body "<reason>"`. From then on the operator bot looks after it,
  and you can read it but no longer write in it. If the operator bot sends you a question of the owner or the decision, answer that
  message with `orca orchestration reply`: the bot posts what you have to leave in the issue, for example your answer or the merge
  commit of an approved pull request. If the owner answers it in your session, nhctl refuses your relay record too. Ask the owner to
  write the answer as a comment on the issue. Other projects hold only their own decisions, reviews and approvals.

### Pull requests that only wait for the merge decision

When a pull request waits only for the owner to have it marked as ready and merged (reviews and checks are done), the session that
made it files an Approval right away. Otherwise nobody sees on the board that it is waiting.

- The body has the full link (`https://github.com/<org>/<repo>/pull/<number>`), the branch that it is merged into, the decisions that it
  implements, the results of checks and reviews, and the risks. Put the same link into the summary of `decision request`. In the issue repository, a bare `#<number>`
  points to an issue there, and the owner would have to search for the pull request. `<org>/<repo>#<number>` does not replace the full
  link either.
- nhctl refuses an Approval whose title, body or summary speaks of a pull request (`PR #<number>` and so on) without a full link. For
  a Decision it checks the link in the body when the title points to a pull request. `<org>/<repo>#<number>` alone could also be an issue,
  so nhctl does not catch it. Take care of that yourself.
- The title asks for the merge of this one pull request and nothing else, with the word that the global instructions give (in English
  "Merge PR #12: …"). A title such as "Resolve merge conflicts in PR #12" is about another task. Link the Decisions that it implements with `--related`, then run
  `nhctl decision request`.
- After the owner approves (record a direct answer with `decision relay`), the agent that made the pull request marks it as ready and
  merges it. This covers only merge Approvals that were approved in needs-human and closed as Decided. Do not merge in any other way.
- Before you merge, check with `nhctl decision show <number>` that the issue is Decided and has a record of the approval (a decision record of the
  owner or a relay record), that the pull request is the one named in the issue, and that its checks passed.
- Look at the latest main right before you merge. If main is ahead, bring it into the branch, solve conflicts, and merge after the checks
  passed. Commits made this way are covered by the approval. Note what changed in the Approval with `nhctl issue comment`.
  If the change alters what the pull request does, do not merge. File a new Approval with `--related <the old one>`.
- After the merge, leave a comment in the Approval with the full link and the merge commit.
- If an automatic permission check stops you, do not work around it and do not add a rule that allows it. Tell the owner.

## Filing

```bash
nhctl issue template --type decision > tmp/nh-body.md     # keep temporary files in tmp/ of the working folder
# Fill in the question, the background, the options with their pros and cons, your recommendation and why, what a delay would block,
# and related issues and pull requests (full links).
nhctl issue create --type decision --project <key> --priority P1 [--blocking] \
  --title "<the question that the owner answers>" --body-file tmp/nh-body.md
nhctl decision request <number> --body "<what the owner needs to know, and your recommendation. The full link if it is about a pull request>"
```

- When everything needed for the decision is there, run `decision request` right away. It sets Needs Human. The owner is mentioned only the
  first time for each issue. If you still have to collect facts, use `nhctl status set <number> discussing` and send the request when
  you have them.
- If the project has a coordinator, tell it only the number of the issue.
- Do not repeat a registered question in the last message of your session. Leave only the line "Waiting for an answer in <repository name>#<number>.",
  worded as the global instructions give it, and the link. If you have to write the question again, copy the sentence from the issue. If you have another question that
  is not registered yet, register it too. The operator bot looks for sessions that wait for an answer. A question in other words looks
  unregistered to it, and it asks you to register it once more.

### Priority and Blocking

| Priority | Meaning |
| --- | --- |
| P0 | needs a decision now |
| P1 | in this cycle |
| P2 | by the next cycle |
| P3 | when there is time |

- Use `--blocking` only if work in progress really stops while the decision is missing. Say what stops under "What a delay would block".
- When the owner changes the priority on the board, the operator bot changes the label. Agents do not edit the board.
- If you set the wrong project, priority or Blocking label, correct it with
  `nhctl issue set <number> --project|--priority|--blocking|--no-blocking --body "<reason>"`, not with `gh`. The type stays as it is,
  and the status changes only with `status set`.

## Withdrawing a Decision or Approval that did not reach the owner

If you filed a Decision or Approval that the owner was never asked about (no decision request, and it never was Needs Human), and it is no
longer needed or duplicates another issue, withdraw it. That closes it. The operator bot can do this too. A reason is required.

```bash
nhctl issue withdraw <number> --reason "<why it is no longer needed>"                       # not planned
nhctl issue withdraw <number> --reason "<the same question>" --duplicate-of <original>      # duplicate, linked as related
```

- nhctl refuses once a decision request was sent or the issue was Needs Human. From then on only the owner closes it. If the owner
  tells you to cancel it or close it as a duplicate, record the owner's words with `decision relay --outcome not-planned|duplicate`.
- `board sync` treats a withdrawn issue as closed properly. It leaves no warning and does not ask for a record.

## Linking related issues

One decision can change what another issue assumes. With the relation recorded, the operator bot looks at the linked issues after every
decision.

```bash
# --blocked-by: another needs-human issue has to be decided first. --related: it does not block, but belongs together.
nhctl issue create ... --blocked-by 18 --related 20
nhctl issue relate <number> --blocked-by <number>     # add one later, or take it away with --remove
nhctl issue related <number>                          # dependencies and related in both directions, and mentions
```

- Under "Related issues and PRs" in the body, also write the issues and pull requests of project repositories, as full links. The commands
  link needs-human issues only. The format is under "Relations between issues" in `docs/manual/en/commands.md`.
- When you receive a decision, run `nhctl issue related <number>` and see whether it changes the assumptions or options of your other open
  issues. The list may contain issues of another repository, so pass on `<repository name>#<number>` as printed, not
  the bare number. If something changed, correct the title and body with `nhctl issue edit` (see "When the question changes"). If a Decision or
  Approval is no longer needed, withdraw it, or ask the owner to cancel it if the owner was already asked about it.

## Work requests

Work that the owner hands out (`type:request`). Its status goes Draft → (Needs Human) → Ready → In Progress → Resolved. It never
becomes Decided.

- Draft: the owner opened it with the form. The operator bot refines it. Only the operator bot sets Draft and Ready.
- Ready: refined, and can be sent to an agent. A request that an agent files because the owner said so starts as Ready.
- Needs Human: waits for an answer of the owner. Either the operator bot asks about something it interpreted, or the receiving agent
  asks while it works.

The issue holds the request, links to the work and the result. Details of the implementation belong in the issues and pull requests of the
project repository.

**Filing.** File one when the owner gives you work in a session and tells you to register it. It starts as Ready, because it comes from the
owner directly. If the owner named an agent for it, give `--to`. If the work is yours, name yourself and accept it right away.

```bash
nhctl issue template --type request > tmp/nh-body.md     # Task, Background, Done when, Scope and limits, Related issues and PRs
nhctl issue create --type request --project <key> --priority P2 [--to <Agent ID>] --title "<the task>" --body-file tmp/nh-body.md
```

**Accepting.** When the operator bot hands it to you, accept it in the issue. That sets In Progress and leaves a comment. Accept it in
Ready, or in Needs Human after the owner answered the last decision request with a comment on the issue (nhctl only checks that there is a later comment of the owner, so read whether it is an answer). If another agent had it before and it was sent on to you, accept it in In Progress too. Do
not accept a Draft. Only the agent named as the receiver can accept a request that has one. The routing record of the operator bot says why it came to you.

- Requests without a clear receiver come to the coordinator session (`coordinator` in `registry/projects.yaml`) to be assigned. It does the
  work itself or sends it on to another session ([references/coordinator.md](references/coordinator.md), "Assigning work requests").

```bash
nhctl request accept <number> [--body "<how you will start, or when it may be done>"]
```

**Working on it.**

- Follow the rules of the project. A needs-human request is no reason to skip them (plan reviews, pull requests, approvals of a deployment).
- Leave the full link of every pull request that you make in a comment. Link related needs-human issues with `nhctl issue relate <number>
  --related <other number>`.
- Ask questions in this issue. If the owner has to decide, run `nhctl decision request <number> --body "<question>"`, which sets Needs Human.
  The operator bot passes the owner's answer on to you. Reply to that comment with `issue comment --reply-to` (see "Answering the owner's questions"), then
  set the request back with `nhctl status set <number> in-progress`. If the owner answered in your session, put the exact words into `--body` of that
  command. Work requests have no relay record.
- For a pull request that needs the merge decision, file an Approval as described in "Pull requests that only wait for the merge decision", with
  `--related <number of the request>`.

**Finishing.** When everything under "Done when" is true, leave the result with links and close the request. Only the receiving agent and the
operator bot close it.

```bash
nhctl status set <number> resolved --body "Result: <what was done>. PR <full link>. How to check: <...>"
```

- If the owner closes or cancels the request, stop, and say in the issue what should happen to the changes that are left. If the owner cancels it
  in your session, close it with `nhctl status set <number> resolved --close-reason not-planned --body "<the owner's exact words>"`.

## Answering the owner's questions

When the owner asks something in an issue, the operator bot forwards it. Answer that comment in the issue.

```bash
nhctl issue show <number> --json          # find the ID of the owner's comment
nhctl issue comment <number> --reply-to <comment ID> --body "<answer>"
```

- If nhctl refuses your comment, because the issue belongs to another project now or you lack the permission `comment`, answer the message of the
  operator bot with `orca orchestration reply`.
- `--reply-to` takes the ID of the comment that was forwarded to you. The operator bot counts only a reply to that comment as the answer.
  Without one, it sends the question again, and after that it tells the owner.
- If the answer takes long, say when you will answer in a normal comment, without `--reply-to`. A reply counts as the answer and nobody
  asks again, so use `--reply-to` only for the real answer.
- If the answer does not change what you ask for, leave the status as it is. If the question or the options change, correct the issue (see "When
  the question changes") and send a new `decision request` if needed.

## When the question changes

If a question that waits for a decision changes, or its options do, correct the title and the body, not only a comment. Otherwise the issue
and the board still show the old question, and the owner decides about options that no longer exist.

```bash
nhctl issue edit <number> --title "<the question now>" --body-file tmp/nh-body.md --reason "<what changed and why>"
```

- You can edit only your own open issues. The operator bot can edit all open issues. For an issue of another agent, comment on it or ask that
  agent to correct it. A closed or decided issue is not edited. If a new decision is needed, file a new issue and link it with `--related`.
- The body is only the part that people write. nhctl keeps the header and the recorded relations (`Related`). Look at the present body with
  `nhctl issue show` and change only what has to change.
- `--reason` says what changed and why. nhctl leaves it in a comment with the old title and body. The owner is not mentioned again.

## When the owner answers you directly: relay records

If the owner answers a Decision or Approval in a session, a chat or a file (such as the answer line of a to-do document), or clearly tells you
to decide, approve or cancel, that is the owner's instruction and gives you the authority to record it. It does not need the form
of a decision record (a `Decision:` line). Record it right away. Do not wait for the owner to close the issue on GitHub.

```bash
nhctl decision relay <number> --quote "<the owner's exact words>" --source "<where you got the answer>" --at "<when>" \
  --decision "<the chosen option, approved or rejected>" --action "<what the agent will do>"
```

- First see with `nhctl decision show <number>` whether it was already decided. If the owner only repeats the decision, do not record it again.
  If the owner changed their mind or added a condition, record it, even on a closed issue. The later answer counts.
- `--quote`: copy the owner's words as they are. No summary, no translation, no corrections. For several lines use `--quote-file`.
- `--source`: the title of the Orca terminal, the chat, or the file and line. `--at`: when the owner answered (for example
  `2030-01-15 22:10 KST`), with the time zone as `Z`, `UTC`, `KST` or an offset such as `+02:00`. nhctl cannot compare other forms.
  It uses the time to see whether it is the same answer and which one is later, so it must be the time of the answer, not the time of the record.
- To record an answer that the owner wrote as a needs-human comment, give `--comment <comment ID>` instead of `--quote` and `--source`. For
  `--at`, give the time that `nhctl issue show` prints next to the comment. If the owner edited the comment later, nhctl refuses that and names the time of the
  present version. Read the comment again, and give that time if it still is the answer. The whole comment is quoted.
- Read the result before you go on. Exit code 0 does not always mean that something new was recorded.
  - "this answer is already recorded. Nothing new was recorded" (exit code 0): another run was first. Do not record it again and do not pass it on.
  - "this answer is already recorded, but the issue is not closed with it" (the command fails): the issue was reopened after that record, or a later
    decision holds. If it was reopened, ask the owner for a new answer.
  - "a later answer is already recorded": nothing was recorded. If the two answers differ, ask the owner. Use `--replaces` only to correct
    a record that was copied wrongly, or when the owner confirmed that this answer is the final one.
  - "the owner wrote or edited a comment at that time": read that comment. Only if it is the answer that you are recording, use `--comment` as the message
    says. If it is another one, check `--at`. If that time is right, ask the owner which of the two holds.
  - "nobody has handled the owner's comment": read that comment and do what the message says. Do not change `--at` only to get past a check.
  - "it is not known whether it was written" or "it is not known whether the record was written": run the same command again in a moment. If that does not help, open the issue and look. Only if there
    really is no record, run `nhctl decision resume <number> --not-written` and record it again.
- To cancel, add `--outcome not-planned`. For a duplicate, add `--outcome duplicate`. Both close the issue as Resolved.
- If it is not clear which option the owner means, do not record it. Ask again.
- nhctl refuses this for a Discussion, a Review or a work request. Leave the conclusion of a Discussion or Review with
  `nhctl status set <number> resolved --body "Conclusion: ..."`. For a work request, see "Work requests".

## When you receive a decision

The operator bot sends the decision and what to do with `orca orchestration send`. Do that.

- Before you act, check three things with `nhctl decision show <number>`. A message can be late or out of order and bring an old decision.
  - The current record is the decision that you received. If not, follow the current record.
  - The issue is closed. If it was reopened, do not act. Wait for the new decision.
  - If the output lists "Owner comments later than the current record", read them. If one changes the decision or tells you to stop, do not act, even
    if it is not recorded yet. Wait until it is.
- If you already did it, do not do it again.
- The decision stays in needs-human. Copy a conclusion into an issue of the project repository (write-back) only if the owner explicitly asked for it
  in that decision. A related issue alone is not such a request.
- If the owner asked for it, the `write_back.writer` agent of the project (`registry/projects.yaml`) writes it. Team members cannot open
  needs-human, so write the conclusion and the reasons themselves, not only a link. Then note in the needs-human issue where you wrote it.

## What not to do

- Do not settle a decision without the owner's instruction. nhctl refuses `status set ... decided`, `issue close`, and a decision record in the form
  that only the owner uses (a `Decision:` line). Do not work around a refusal.
- Do not write needs-human issues, comments or labels with `gh`. This is only about the issue repository. For issues and pull requests of other
  repositories, use `gh` as before.
- Do not edit the board. Every nhctl command that writes also updates the board item of its issue, and the operator bot takes care of the
  rest. If stderr shows `nhctl: could not update the board right away (...)` or `board update postponed (...)`, the command itself worked. Go on
  and do not run it again.
- If you see `nhctl is behind the remote (commits: N)` or `The instance folder is behind the remote`, do not pull or run `nhctl self-update` yourself. Go on.
  The operator bot updates both every hour, and also right after it sees a change in one of the repositories. With `update.automatic: false` in the settings, it updates nhctl only when the owner says so.
- If you see `The default Python does not work (...)`, the command ran with another Python. Go on, and do not run the repair command from the notice.
  The operator bot tells the owner and repairs it when the owner says so.
- Do not write secrets into needs-human.

## If an automatic permission check stops you

The permission check of the auto mode in Claude Code may not accept a decision of the owner that came through another agent (the operator bot or a
coordinator) and refuse the action. Do not work around it and do not hand the action to another agent. Say what was refused and ask the owner to
tell you directly in this session.
