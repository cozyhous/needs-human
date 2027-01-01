# How it all works together

What happens between the question of an agent and your answer, what you can rely on, and where the limits are. All pages are in [the list of documents](../../../README.md#documents), the rules with their reasons in [design.md](../../design.md).

## The parts

| Part | What it is |
| --- | --- |
| `nhctl` (`bin/`, `nhctl/`) | the command line tool for agents and the operator bot |
| [needs-human-agent](../../../skills/needs-human-agent/SKILL.md) | the skill for project agents: what to ask, how to file it, how to record your answer |
| [needs-human-operator](../../../skills/needs-human-operator/SKILL.md) | the skill for the operator bot, with its watch scripts and the prompts of its automations |
| [needs-human-setup](../../../skills/needs-human-setup/SKILL.md) | the skill for setting everything up together with you |
| [templates/instance/](../../../templates/instance/) | examples of your settings, your list of projects and agents (the Registry) and the issue forms |

Your own values, such as the names of your repositories and projects, never go into the repository of the tool. They are in the **instance folder**, a checkout of your private issue repository. The checkout of the tool is the **tool folder** and is the same for everybody.

## What you can rely on

- **When a question is filed.** The rules that you give your agents tell them to file a question themselves when you have not answered it in the session for 30 minutes (you can change the time), and to ask for your approval at once when a pull request only waits to be merged.
  An [optional check](watches.md#sessions-that-wait-for-an-answer-optional) of the operator bot finds sessions that did not do so. All this goes for sessions that start after the installation.
- **Whose answer it is.** Agents write through a GitHub App and `nhctl`, and `nhctl` settles a decision only with your answer. For a comment on GitHub it checks that your account wrote it. For an answer in a session it needs your words, the place and the time, but it cannot check them there: that part rests on the agent quoting you correctly.
  Programs that use your `gh` login can also write as you.
- **Which answer counts.** Either way the issue keeps your own words, the time and what follows from them. When you change your mind, the latest answer counts.
- **Who merges.** The proposed rules let the agent that made a pull request mark it as ready and merge it, once you have approved exactly this merge and the checks have passed. You can keep both to yourself instead ([install.md, step 5](install.md#5-watches-skills-rules)).

## An example with the commands

An agent needs a decision. It works in the folder of a project that is registered with the key `app`, so `nhctl whoami` shows its Agent ID there. The issue repository is `alice/inbox`. The agent starts with an empty outline:

```bash
nhctl issue template --type decision > body.md
```

It writes the background, the options and its recommendation into `body.md`. Here, option A moves database access into a repository layer that runs as a service of its own. Option B leaves the queries where they are and needs no extra service. Then it files the question. `P1` means that it needs an answer in the present round of work, and `--blocking` that work has stopped for it:

```bash
nhctl issue create --type decision --project app --priority P1 --blocking \
  --title "Do we add a repository layer?" --body-file body.md
```

`issue create` prints the number and the address of the new issue, here `#42`. In commands the agent writes it with the name of the repository, and asks you:

```bash
nhctl decision request inbox#42 --body "I recommend option B, because it is cheaper to run."
```

This command sets the status Needs Human and mentions you. The question is now also in the view Needs me of your board ([a picture of it](setup.md#views)).

You read the issue `inbox#42` and answer in your own words, in a comment or in the session of the agent. You run no command and do not close the issue. Only without an operator bot, tell the agent when you have answered in a comment. When you answered in the session, the agent records it, which closes the issue as Decided:

```bash
nhctl decision relay inbox#42 --quote "Let's go with B. Running costs matter more." \
  --source "terminal app-main" --at "2030-01-15 22:10 +01:00" \
  --decision "Option B" --action "Implement option B"
```

When you answered on GitHub, the operator bot records it with the ID of your comment and passes the answer to the agent. Before the agent acts, it checks the record with `nhctl decision show inbox#42`.

## The way of an answer

```text diagram
What the owner does
 ├─ comments on or closes an issue ─→ webhook of the App ─→ Orca automation (where: the owner, this repository)
 │                                      └→ run of the operator bot (one run for each issue at a time)
 └─ moves a card on the board ─→ (no event) ─→ precheck of the hourly check: `board sync` copies it into the labels
                                          └→ run of the operator bot, if something changed or a comment has no answer

What an agent writes with nhctl (new issue, label, status)
 └─ when the command ends, it updates the board item (`gh` of the owner) ─→ `board sync` of the hourly check does the rest

The operator bot
 1. brings labels and board in line with `board sync`
 2. reads what the owner did, again from GitHub
    - an answer on an open Decision or Approval ─→ closes it with `nhctl decision relay --comment`, which quotes the owner
      When another run already recorded the answer, it stops here. When that run was interrupted, or the owner wrote the
      record, nobody knows whether the decision was forwarded, so it goes on
    - a question, or an instruction that is not a decision ─→ forwards it to the agent and marks that with `--forwarded-to`
    - unclear ─→ asks the owner on the issue
 3. finds the agent that asked, or the one that has the work request
    - issue made with nhctl: `Agent` in the header of the issue
    - issue made from a form: "Requested by" in the form
    - work request: the last routing or acceptance record. If there is none, the operator bot handles it itself
    → `registry/agents.yaml` (workspace, terminal title) and `registry/projects.yaml` (path) → `orca terminal list`
    → for a decision: `nh_decision_impact.py claim` (the right to send) → `orca orchestration send` → `nh_decision_impact.py forwarded`
 4. looks at related issues with `nhctl issue related`. If a premise or an option changed, it leaves a note there and has
    that agent correct its question
 5. looks for comments of the owner that are left: `nh_hourly_attention.py --list`

The agent that asked
 - after a decision, does the work (the decision stays in the issue repository. It is written into the project repository
   only when the owner asks)
 - after a question, answers on the issue with `nhctl issue comment --reply-to`
```

## Preventing duplicate deliveries

When the operator bot handles a comment of the owner on an open issue, it leaves a relay record, which closes the issue, or a comment
by nhctl. The last comment on the issue is then no longer the owner's, and the hourly check does not pick it again. (For later comments on a closed Decision or Approval see the `decision` watch below.) The
check goes by this state and not by a time, because a time could skip an answer that the owner wrote on another issue meanwhile.

Two runs may still look at the same comment at the same time:

- The hourly check does not pick comments that were written or edited less than 10 minutes ago.
- `nhctl decision relay` locks each issue and records the same answer only once. The second run is told that it is already recorded.
- Only the run that got the right to send with `nh_decision_impact.py claim` forwards a decision. It does not get that right while there is a later comment of the owner that nobody
  checked, when the issue was reopened, or when an issue that was not made with nhctl does not say clearly which agent needs the decision.
  In the last case the operator bot finds out which agent it is and runs `claim <number> --to <Agent ID>`.
- A question or an instruction has no such lock. The run sends it and then marks that on the issue with `--forwarded-to`. If two runs overlap there, or one stops in between, the agent may get it twice.

## Finding undelivered decisions

A run may stop after it recorded a decision and before it forwarded it. The `decision` watch of the hourly check wakes the operator bot in three cases: the requesting agent needs a decision, and
there is no mark of its delivery `watch.decision.grace_minutes` (20 by default) after it was recorded; a record was interrupted; or the owner wrote or edited a comment
after the decision. It looks for the mark only on decisions that were recorded, or claimed for sending, after `init` saved the baseline ([step 10 of setup.md](setup.md#hourly-check)).

## When an answer cannot be delivered

- **No session fits.** The operator bot looks for the session of the agent at the moment of delivery. If no running session matches the agent that asked, or more than one does, it does not guess and sends nothing. It
  says so on the issue and tells the owner. The answer stays on the issue and is not sent again by itself. Open a session of the agent later and have it run `nhctl decision show <number>`.
- **Without Orca** nothing is delivered automatically. Tell the agent that you answered. What it does then, and what you record yourself, is in [setup.md, "Without Orca"](setup.md#without-orca).
- **A webhook was lost.** On open issues the hourly check finds only the comments that [watches.md](watches.md#what-the-hourly-check-does) describes: the last one, apart from those of the sync, and comments that the owner edited after it. When the event of a comment was lost and somebody
  else commented before the check, the check does not find it. If a comment of the owner gets no reaction, look in Recent Deliveries of the App and send
  the event again with Redeliver (GitHub allows that for 3 days), or tell the operator bot the number of the issue. The steps are in [operations.md, "Troubleshooting"](operations.md#troubleshooting).

## Limits

- The watches read a limited number of issues, the newest ones by the time they were created: `request` 200 work requests, `decision` 1,000 issues, and `issue` 500 issues and 50
  merged pull requests of each repository that was added with `add-repo`. What happens to older ones is not reported. An older issue that matters can be added to `issue` by its number with
  `add`. It is then read in every check. `nhctl issue list --type request --state open --limit 0` shows all open work
  requests, `nhctl decision show <number>` a single decision.
- The locks, the progress, the right to send and the marks of delivery are in the state folder of this computer. Do not run the operator bot on two computers.
- If a run stops right after it sent a decision and before it marked that, the decision may be sent once more. The watch then reports the decision with `claim_expired`. Read the session of the agent before you send it again. When the message is there already, only note
  that (`nh_decision_impact.py forwarded`, in `references/owner-actions.md` of the skill `needs-human-operator`). The order of deliveries is not guaranteed either. So the
  receiving agent checks the record that is in force with `nhctl decision show` before it acts.
- The `question` watch does not follow questions that were forwarded from a closed issue. The operator bot adds a bot item for such a question and
  looks at it whenever it runs.

## Related issues

A decision can change the premises or options of another open issue. Agents record such relations with `--blocked-by` and `--related` when they file an
issue. For every decision, the operator bot looks at all dependencies, related issues and mentions again with
`nhctl issue related <number> --json`. If something changed, it leaves a note on that issue and has the agent that asked correct its question. It records a relay
there too only when the words of the owner clearly answer that issue as well.

## Work requests

The operator bot hears about a work request that the owner opened with the form through the webhook, and about one that an agent filed with nhctl at
the hourly check. A request from the form starts as Draft. The operator bot checks the project and puts the draft into the structure of a request (`issue edit`). If only the
structure changed, it sets the request to Ready. If it added its own interpretation, it first asks the owner about that part only (Needs Human) and sets Ready after the
answer. Then it chooses the receiving agent, records it with
`nhctl request route` and hands the request to that session. A request that an agent filed starts as Ready. The receiving agent takes it with
`nhctl request accept` when it is Ready, does the work, and closes it as Resolved with the result and links. Requests in progress that did not change for a long time are listed in
the result of the hourly check.

## When the owner answers directly in an agent session

If the owner explicitly answers a Decision or Approval there, the agent that got the answer records it at once with
`nhctl decision relay` (skill `needs-human-agent`). If another agent had asked, the operator bot forwards the decision to that one. An agent cannot write on issues of
another project, also not on its own question after it was moved to the tool project. Then it asks the owner to write the answer as a comment on the issue, and the operator bot records it. Work requests have no relay record: the
agent that has the request sets it back to In Progress with the owner's words, or closes it when the owner canceled it.
