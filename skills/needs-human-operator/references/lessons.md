# Operating rules and their reasons

Rules that came out of running needs-human, and what goes wrong without them. Read this once before you handle anything. Incidents and
dates of an instance belong in the records of that instance.

## Principles

- **The design document is a starting point.** You do not have to follow it word by word. When you see something to improve while running
  needs-human, tell the owner.
- **Word rules so that they do not block what the owner allowed.** For example, not "only the owner decides", but "The owner decides. When the owner
  explicitly instructs or allows something, do that."
- **The rules for nhctl apply only to the issue repository.** Issues and pull requests of other repositories are written with `gh` as before. State
  this scope wherever the rules are written down.
- **Start with one project.** nhctl is installed for the whole computer, but the global instructions apply only to the pilot project and the
  operator bot. Add more projects when the pilot runs without problems.
- **Do not touch secrets.** Refer to the private key of the App only by the name of its Keychain item. Do not accept or copy the key
  itself.
- **Write procedures into skills.** What is only in the memory of the operator bot or in one session cannot be set up the same way elsewhere.
- **Keep the tool apart from the values of the instance.** The documents of the tool contain only general rules. Projects, names of bots and records
  of incidents belong in the instance: its settings (`config/instance.yaml`), its Registry and its records. The ID of the operator bot names its role
  (`global:claude:operator`). Former IDs are accepted as aliases in the Registry.
- **Issues about nhctl itself belong to the project whose coordinator is the operator bot.** That covers the tool and decisions about it, smoke
  tests, tests of permissions, and operating rules. Correct a wrong project, priority or Blocking label with `nhctl issue set`. A correction with the owner's `gh`
  looks like something the owner did and wakes the webhook automation.

## Decisions

- **An answer that the owner gave directly becomes Decided through a relay record.** When the owner answers an agent outside GitHub, that is an explicit
  instruction and gives the agent the authority to act. A relay record with the words, the source and the time has the same effect as a
  decision record from the owner's account.
- **One record and one message for each answer.** The webhook run and the hourly check each look for owner comments that are left. A run takes
  several minutes, so another run can pick up an answer that is being handled, record it twice and send it twice. That is why
  answers are recorded with `decision relay --comment`, which lets nhctl recognize the same answer, and only the run that got the right to send with
  `nh_decision_impact.py claim` sends the decision. Comments younger than 10 minutes are left alone when looking for what is left.
- **Recording and forwarding are checked separately.** If a run records an answer and then stops, the issue shows Decided although the decision never
  reached the agent. So `forwarded` is recorded after sending, and the `decision` watch reports decisions without it. A second run
  may stop when it sees "this answer is already recorded". The watch finds a message that was not sent.
- **The later answer is the valid one.** Owners change their minds and edit comments. New answers are recorded on closed issues too, and the valid
  record is the one that the owner gave last, not the one that was recorded last. Messages can arrive in the wrong order, so the
  receiving agent also runs `nhctl decision show` before it acts. While there is a later owner comment that nobody recorded, the earlier
  decision is not sent until somebody has read and judged that comment.
- **Text in an input line is not an answer of the owner.** `draft` in `orca terminal read` is text that was not sent yet. The owner may still be typing, or
  the CLI of the agent suggested it. Taking it for an answer would record a decision that the owner did not make. Only what was really sent in the
  session, or is recorded in needs-human, is an answer.
- **What the owner has to do after an approval belongs in the approved issue.** If a step that only the owner can do, such as MFA or typing a confirmation, is filed as
  a new question, the owner is asked twice for something already approved. If the approved issue has the step, do not file it. If no
  approved or open issue has it, file an Approval.
- **Moves on the board.** When the owner moves a Decision or Approval to Resolved, it is not closed. The owner is asked once for the reason to close it. When
  one is closed without a record, a decision record is requested once. Board sync runs every hour.
- **The board is updated right after nhctl writes.** Issues that agents filed with nhctl used to appear on the board with an empty Status, Kind and
  Project. Writes of nhctl do not wake the webhook, so the fields were filled only by the hourly board sync, and the Needs Human view could
  miss a request for up to an hour. Now a command that writes updates the board item of its issue at the end by the same rules, together with its baseline
  (with the owner's `gh`; if that fails, the command still succeeds). The hourly board sync covers the owner's own moves and what was
  missed. The fields of the board were the gap. Do not make up for that with things like prefixes in titles.
- **An archived item is not a missing item.** The list of board items (`items` in GraphQL) leaves out archived ones by default. Board sync
  would then add an item again that auto-archive had archived, and adding it takes it out of the archive. The fields of an archived item cannot be changed
  either. So sync reads archived items too, leaves those of closed issues alone, and restores and updates an item only when its
  issue was reopened.
- **The owner may answer in a plain comment.** Do not wait for a format. The operator bot records the answer with `decision relay` and
  sends it to the session of the agent that asked with `orchestration send`. A card that was only moved to Decided settles nothing by itself: there has
  to be a record of the owner's answer. The hourly check wakes the operator bot not only for failures but
  also for what the owner did (comments, closed issues, changes of the status).
- **Decisions stay in needs-human.** It is easy to read too much into a decision and ask an agent to "leave the conclusion on the issue in the
  project repository". Such a write-back is not a regular step. It happens only when the owner explicitly asks for it in that decision. That a
  related issue exists is not a request. Do not list a note in a repository as something to do when you forward a decision.
- **Look at related issues together.** The answer to one issue can change what another open issue assumes, or make one of its options pointless. Whoever handles
  only the issue with the comment misses that. So for every decision or answer, find dependent, related and mentioned issues with
  `nhctl issue related`, and correct the title and the body of a question whose assumptions or options changed. If you only leave a note, the owner
  still decides from the outdated options in the body. Decisions recorded by project agents do not wake the operator bot, so the `decision` watch reports them until
  the check is done.
- **A pull request that only waits for the merge decision is filed as an Approval.** Otherwise the board does not show that it waits for the owner to have it
  marked as ready and merged. When reviews and checks are done, the session that made it files the Approval right away, with the full link of the
  pull request, the decisions it implements, the results of checks and reviews, the risks, and `--related` for those decisions. `PR #<number>` alone points to an issue
  of the issue repository, and the owner has to search for the pull request. Put `https://github.com/<org>/<repo>/pull/<number>` into the body and the summary
  of the request.
- **The agent that made an approved pull request merges it.** Right before that it looks at the latest main, brings it in, solves conflicts and waits for the checks to pass
  (those commits are covered by the approval and noted on the issue). If the pull request then does something different, it needs a new approval. After the
  merge, the issue gets the link and the merge commit. Nothing is merged without a record of the approval. The operator bot checks every
  merged pull request for an approved Approval. In a repository shared with a team, it checks only the pull requests of the accounts in
  `merge_audit_authors`.
- **There is no permission rule that lets every agent merge.** The aim is that a merge happens only after an approval in needs-human. The owner lets the agent
  that made a pull request merge it only for a merge Approval that is closed as Decided, and before merging the agent checks with
  `nhctl decision show` that the record of the approval and the pull request match.

## Events and checks

- **GitHub events in Orca do not start from what the owner does,** because the bot works with the owner's account. So the webhook of the needs-human
  App (Issues, Issue comment) goes to a webhook automation of Orca, whose `where=` lets only events sent by the owner through.
- **No markers based on time.** If "handled until" is moved to now, an owner comment that arrived on another issue in the meantime lies before the marker and is
  never found. Use the state instead (`nh_hourly_attention.py --list`): an open issue whose last comment is the owner's is not
  handled. When it is handled, it is closed by a relay or followed by an nhctl comment. A comment that board sync wrote by itself does not count.
- **Skip only what is certain.** The check for waiting sessions leaves a session alone only when it is certain that every question in its last message belongs to an open
  Needs Human issue, because a message may link one issue and also ask something that is not registered. Unnecessary wake-ups are not avoided by skipping
  more, but by the rule that a session does not repeat a registered question (skill `needs-human-agent`).
- **Forwarding is not answering.** When a question of the owner is sent to an agent and a comment says so, the issue is no longer in the list of those whose last comment is
  the owner's, and nobody would notice that the answer never comes. So `--forwarded-to` marks the comment, and on an open issue the `question` watch follows it until the agent
  answers that comment. A question on a closed issue gets a bot item instead. Its steps advance only with an `ack` after the work is done. If they advanced earlier, a message that failed to
  go out would be lost.
- **A watch that cannot finish wakes the bot.** Orca silently skips a run when its precheck fails or takes too long. Then it looks as if there were nothing to do
  although the watch stopped, and what earlier watches found is not reported either. So `nh_watch_precheck.py` stops before that limit, and
  when a watch did not finish, it writes down why and wakes the bot.
- **The agent that asked is named in the body of the issue.** The header of an issue made with nhctl is at the top of its body. The header of a comment names the agent
  that wrote the comment, and relay records by the operator bot have the ID of the operator bot. Taking the first comment would send the decision to the wrong
  agent.

## Sessions and permissions

- **The automatic permission check of Claude Code does not treat a forwarded decision as an instruction of the owner.** It may refuse a decision that the operator bot or a
  coordinator passes on, because it looks like an attempt to weaken oversight. In that case, tell the owner to give the instruction directly in that session. Do
  not work around the check, do not pass the work to another agent, and do not add rules that weaken it.
- **Follow the rules of the project repository.** For example, when a repository does not use labels on its issues, keep `write_back.labels: false` in
  `registry/projects.yaml` and stick to it. The issue repository uses labels.
