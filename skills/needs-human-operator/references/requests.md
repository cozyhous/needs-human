# Work requests

A work request (`type:request`) assigns a task to an agent. The owner opens it with the issue form, or tells an agent in a session to file it.
That agent uses `nhctl issue create` as for any other issue, with `--type request` and, if the owner named the receiving agent, `--to <Agent ID>` (the whole
command is under "Work requests" in the skill `needs-human-agent`). It tracks work and asks for no decision, so it never becomes Decided.

| Status | Meaning | Who sets it |
| --- | --- | --- |
| Draft | The owner opened it with the form. Nobody refined it yet | the issue form (first status) |
| Needs Human | The owner needs to confirm an interpretation, identify the project, or answer a question that came up during the work | whoever asks (`decision request`) |
| Ready | It is refined and may be sent | only the operator bot (`status set ready`). A request that an agent files in a session because the owner told it to starts as Ready |
| In Progress | The receiving agent works on it | the receiving agent (`request accept`) |
| Resolved | Closed with its result, or closed or canceled by the owner | the receiving agent, the operator bot, the owner |

The operator bot handles a Draft in the order below. These steps need judgment, so each one says what to look at. A request filed by an agent
starts as Ready. Skip steps 1 and 2 for it and begin with step 3.

## 1. Check the project

- If the project label is missing or does not fit the content, correct it only when the content makes the project clear.

  ```bash
  nhctl --agent <operator-id> issue set <number> --project <key> --body "<why it is this project>"
  ```

- If it is not clear, do not guess. Name the projects that are possible, ask the owner on the issue, and set Needs Human with it.

  ```bash
  nhctl --agent <operator-id> decision request <number> --body "Which project is this for? Possible: <key> (<reason>), <key> (<reason>)"
  ```

  When the owner has answered, set that project with `issue set` and go on refining. The status comes after that. A work request is not a
  Decision, so do not record the answer with `decision relay`.

## 2. Refine the owner's draft

The owner often writes only a draft. Rewrite it in the structure of a request.

Before that, note what the owner chose in the selection fields at the top of the form: project, receiving agent, priority. If the field with the
receiving agent is empty, the owner chose none. An agent that is named there has to be able to take a request of this project: it is in
`nhctl agents --project <key> --json`, and its `permissions` have `accept`. If the field holds anything else, or you corrected the project and the
agent does not fit any more, ask the owner which of the possible agents is meant. **Keep these three fields** above the parts below, as the form
wrote them: the same titles, answers and order, also in every later edit. nhctl reads the receiving agent from there. Without the field, nobody
notices that the owner had chosen another agent: `request route` without `--to` sends the request to the coordinator session.

| Part | Content |
| --- | --- |
| Task | what to do, in one or two sentences |
| Background | why it is needed, facts and limits that matter |
| Done when | what has to be true at the end, and how to check it |
| Scope and limits | what not to do, what not to touch |
| Related issues and PRs | issues and pull requests in the project repository, other needs-human issues |
| Suggested priority | only if you would choose another one than the label, with the reason. The label keeps the owner's value |

- Use what is around it: related needs-human issues (`nhctl issue related <number>`, `nhctl issue list --project <key>`), and recent work and
  the state of the project repository (its latest issues and pull requests, only read with `gh`).
- Keep to what the owner meant. Do not widen the scope, and do not add demands that the owner did not write.
- Change the body. The comment about the edit keeps the owner's draft, folded.

  ```bash
  nhctl --agent <operator-id> issue edit <number> --body-file <instance-dir>/tmp/req<number>.md --reason "Put the owner's draft into the structure of a request"
  ```

- If something that is needed to start is not clear, do not make it up. Ask the owner one thing on the issue (`decision request`, which sets Needs
  Human) and go on after the answer.

**The status after refining (Draft → Ready).**

- If you only moved the owner's draft into the structure and added nothing, set Ready.

  ```bash
  nhctl --agent <operator-id> status set <number> ready
  ```

- If you added an interpretation or an assumption (you chose a scope, made "Done when" concrete, read an unclear word one way), do not
  set Ready yet. List only what you added, one by one, ask the owner, and leave it at Needs Human.

  ```bash
  nhctl --agent <operator-id> decision request <number> --body "While refining the request I read it like this. Is that right? 1) ... 2) ..."
  ```

- When the owner has confirmed it, change the body as the answer says (`issue edit`) and set Ready. If the owner sees it differently, follow
  the answer.

## 3. Choose the receiving agent

Read the issue and all its comments again. An agent may be named in these places. Take the first one that names an agent:

1. a comment of the owner that says who should do the work. The last such comment counts, also when the owner wrote about something else after it,
   for example confirmed the refined request. If it leaves the choice to you, choose as described below the list. A comment that only mentions an agent for another reason does not count ("include the tests that B wrote")
2. the `To` line of the header, if the request was filed with `--to`
3. the field `Receiving agent` of the form. If the field is missing although the owner opened the request with the form, look at the draft in the
   comment about the edit. If it holds anything but one Agent ID of the Registry, or somebody added a note above it, find out which agent the
   owner meant

If that agent cannot take a request of this project (step 2), `request route` refuses it, also with `--to`: ask the owner which of the possible
agents should do it. If no agent is named, take the one that fits best:

- what the Registry says about each agent: `nhctl agents --project <key>` (description, terminal title, who is the coordinator)
- what each session is doing now: `orca worktree ps`, and the terminal titles of the Registry in `orca terminal list --json`
- which agent had the related issues and pull requests: the `Agent` line in the header of those issues, `nhctl issue related <number>`
- the files and the area that the request touches

If no agent clearly fits, send it to the coordinator session of the project (`coordinator` in `registry/projects.yaml`) and let it assign the
request. The routing record names the agent you chose and gives the reason in one line.

## 4. Send it

A request is sent when it is Ready. nhctl does not route a Draft.

```bash
nhctl --agent <operator-id> request route <number> --to <Agent ID> --reason "<why this agent, in one line>"
```

Always give the agent that you chose in step 3 with `--to`. Without it, nhctl takes the one in the last routing record, in the header or in the
form, or else the coordinator. It does not know a later answer of the owner, and it refuses a field of the form that does not hold exactly one
Agent ID.

This leaves a routing record on the issue (receiving agent, who chose it, reason) and prints the workspace and the terminal title for finding the
session. Send a handoff to that terminal.

```bash
orca orchestration send --to <terminal handle> --type handoff \
  --subject "Work request <repo-name>#<number>" --body-file <instance-dir>/tmp/req<number>-handoff.md
```

Put into the message:

- the link of the issue, and the task and "Done when" in short
- how to accept it: `nhctl request accept <number>`
- how to go on: follow the rules of the project. Comment on this issue with the link of every pull request made in the project repository.
  Link related needs-human issues with `nhctl issue relate <number> --related <other number>`. Ask questions on this issue. When a pull request needs the
  merge decision, file an Approval with `--related <number>`. At the end, close the request with the result and links:
  `nhctl status set <number> resolved --body "<result>"`

If the receiving agent is you, there is no session to send it to. That happens in the tool project, where you are the coordinator. Accept the request
yourself with `nhctl --agent <operator-id> request accept <number>`, do what your rules allow, and tell the owner what somebody else has to do. When the
owner answers or cancels it later, go on as "You are that agent" in section 3 of `owner-actions.md` says.

If no terminal matches, or more than one does, do not send. Tell the owner. If a coordinator session received the request and gives it to another
session, it routes it again with `nhctl request route <number> --to <Agent ID>`.

**Tracking item.** After sending, keep one bot item (`orca bot item`) until the request is done. If there is one already, do not
make another.

```bash
W=~/.agents/skills/needs-human-operator/scripts/nh_request_watch.py
/usr/bin/python3 -I $W item <number>            # the linked item, or an empty line
/usr/bin/python3 -I $W link <number> <item>
```

## 5. While it is in progress

The `request` watch of the hourly check writes down what changed on requests that were sent. For every entry in the files that
`nh_request_watch.py take` hands over, read the issue again and handle it:

| Kind | What to do |
| --- | --- |
| `new` | If there is no tracking item, make one and link it |
| `changed` | Write one line on the item about what changed. If the request is Resolved or closed, write the result and the links, close the item, and tell the owner the result in one line |
| `routed-unaccepted` | Nobody accepted it for `watch.request.unaccepted_minutes` after it was sent. Remind the receiving agent once. If the project has a coordinator and the request went to another session, ask the coordinator to pass it on. If the receiving agent is you, accept the request yourself (step 4). This appears once each time the request is sent, and only while it is Ready. One that was sent on while it was In Progress appears as `stale` if nothing happens |
| `stale` | It is In Progress and did not change for `watch.request.stale_days`. This appears once a day. Tell the owner in one line and log it on the item. Do not press the agent and do not close the request |
| `errors` | Reading failed three times in a row. Tell the owner in one line |

- When the receiving agent asked a question on the issue and the owner answers, forward the answer to that agent as on any other issue
  (section 3 of `owner-actions.md` says which agent has the request; it is not the one in the `Agent` line). It sets In Progress again itself.
- A request that an agent files with nhctl (it starts as Ready) does not wake the webhook. Ready requests that nobody routed or accepted yet are
  listed by `nh_hourly_attention.py --requests` in the hourly check. If the agent that filed it accepted it right away, it is not in
  that list.
- `nh_hourly_attention.py --drafts` lists Drafts that the operator bot did not refine yet. They are rare, because a request that the owner opens
  with the form wakes the webhook. If there is one, begin with step 1.
- An agent accepts a request when it is Ready. From Needs Human it may accept only after the owner has answered the last decision request with a comment on the issue (`request accept` only checks that there is a later comment of the owner, not that it is an answer). A
  request that was sent on to another agent while it was In Progress is accepted by the new one in that status.
- If the owner closes or cancels a request, handle it like other issues that the owner closes. `board sync` sets the status to
  Resolved. The operator bot tells the receiving agent to stop and closes the tracking item. When the owner canceled it only in a comment, first close
  it with `nhctl status set <number> resolved --close-reason not-planned --body "<the owner's words>"`.
- A request that was finished before the first check after it was sent appears in none of these files. So look at the open tracking items in every
  run (`orca bot item list`), and treat one whose issue is closed like `changed`.
