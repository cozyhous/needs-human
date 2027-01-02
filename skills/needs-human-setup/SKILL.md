---
name: needs-human-setup
description: >-
  Use when the owner wants needs-human installed on this Mac, or an installation checked, finished, repaired or removed, and when
  `nhctl setup status` says that something is left: talk through the choices with the owner, run install.sh and `nhctl setup` step by step, show the owner what each step would
  change, wait for the answer, and say where to click for the login, the GitHub App, its key and the webhook. Not for filing questions
  (skill needs-human-agent) and not for running needs-human day by day (skill needs-human-operator).
---

# Setting up needs-human with the owner

First you and the owner decide together what the installation shall be like. Then you run the commands, and the owner agrees to each change and does what needs a login, a consent or a secret. The
page for this is `docs/manual/en/install.md` in the tool folder. Read it first. `docs/manual/en/setup.md` has the same steps by hand,
`docs/manual/en/operations.md` updating, troubleshooting and how to remove everything. If this skill says something else, those documents are right.

Speak with the owner in their language. What nhctl prints is English: say in your own words what it means, and give names, addresses and
commands exactly as printed.

## Rules

- **Apply only what the owner has agreed to.** Show the plan, ask, and wait. A yes counts for the plan with this ID. If the ID is another one afterwards, show
  what is different and ask again. For a new repository, the owner may say yes to `labels`, `board`, `views` and `forms` together,
  after you have told them what these make, and that `views` deletes the empty first view of a new board. Plan each one all the same, and ask again when a plan has anything else in it. Every other step gets its own yes.
- **Never handle a secret.** The private key of the App, the webhook URL and tokens must not get into this session. Do not run `nhctl setup app`
  or `nhctl setup import-key`, read a downloaded `.pem` file, read the item in the Keychain, or ask for any of them. If the owner pastes one here,
  do not repeat it. Tell them to make a new key (page of the App) or address (**Rotate key…** in Orca).
- **Confirm only what the owner has seen.** `nhctl setup confirm` notes what a person saw on a screen. Ask with the words that `status` prints, and run it
  only after a clear answer.
- **Do not work around a stop.** When a step finds something that setup did not make, it stops. Do not delete, rename or overwrite that thing, and do not
  edit `setup/record.json` or `setup/trial.json`. Show the owner what was found. `adopt`, `--not-made`, `--drop-change`, `--restart-from-now`, `--again` and `--no-ping` each
  need a yes of their own, after the owner has looked at what the text names.
- Do not do by hand what a step does (`gh repo create`, `gh label create`, `orca automations create` and so on). Setup would not know the result as its own.
- Run `nhctl`, `gh` and `orca` outside of a sandbox. Inside of one, the Keychain, GitHub and Orca can look as if they were missing.
- Install nothing without asking, also not Homebrew, Python or `gh`. Before `install.sh` has run there is no `nhctl`: "What you need" in `docs/manual/en/install.md` has the commands then. After that, `nhctl setup status system` says what is missing and how to get it.

## Start

Only look until the owner has agreed to the summary in [Decide together](#decide-together). Reading is fine. Make, change or install nothing before that.

**First see whether this session is the right one** (`docs/manual/en/install.md`, "In which session"). It has to run on the Mac on which needs-human is to be installed. When there is an `orca` command, run `orca bot chats`:

- It asks for a name with `--bot`: this is no chat of a bot. Everything can be done here.
- The chat with `(this chat)` is called Home Chat: everything can be done here too, also when this bot becomes the operator bot.
- It is another chat: if this bot becomes the operator bot, `webhook` and `automations` have to be done somewhere else. Say so in your first message, and propose to begin in an ordinary session or in the Home Chat, with the same text. When the owner wants to stay here, go on, and remind them before `webhook`.

1. Begin with a short message: what needs-human is for (questions of agents become issues, the owner answers in one place, the answer is recorded), that you only look for now, and what you look at. Then do items 2 to 4 without waiting.
2. Find the tool folder: a checkout of needs-human on the branch `release`, at a fixed path, outside of any other repository. This skill lies in it
   (`skills/needs-human-setup`). If there is none yet, propose a path in the talk. It goes into the summary, and you clone in item 5. When the
   owner names another branch, for a trial, stay on that one. Look whether it lies where it has to: `git -C <tool-dir> rev-parse --show-toplevel` names the folder itself, and the same command for the folder above it fails.
   If not, propose another path in the same way.
3. Run `command -v nhctl` in the shell of the owner, `ls -l ~/.local/bin/nhctl`, and `cat ~/.config/needs-human/instance`. If another program is called nhctl, stop and show it. If the link leads into another
   checkout of needs-human, or that file names a folder, there is an installation already. Do not make a new one over it. Ask whether the owner wants to go on with that one (then use its tool folder and its skill), or a second
   one beside it for a trial ("A second installation" in `docs/manual/en/setup.md`, by hand).
4. When `~/.local/bin/nhctl` leads into the tool folder, run `~/.local/bin/nhctl setup status`. If an instance is there already, tell the owner how far it is, what the steps that are left make or change, and what only they can do. Do not go through the choices again: ask only for what these steps need. After a yes to going on,
   continue with the command beside `next`.
5. For a new installation, decide together first. After the yes to the summary, clone if there is no tool folder yet: show `gh repo clone cozyhous/needs-human <tool-dir> -- --branch release` and wait for a yes. Then tell the owner what `install.sh` does: it downloads two Python packages into `<tool-dir>/.venv` and makes the
   link `~/.local/bin/nhctl`. Show `<tool-dir>/install.sh --dry-run`. After a yes, run `<tool-dir>/install.sh`. If it stops, show what it says, and do not go on. From now on call
   `~/.local/bin/nhctl` with its path, and run its `setup status`.

## Decide together

The owner may not know yet whether they want all of this. Talk with them before you ask for values. Keep each message short. Tell what you found in the same message as part 1, or right after it, and begin with the first choice.

**1. Say what will happen,** in a few sentences:

- On GitHub: a private repository for the questions and answers with labels and forms, a board, and a GitHub App of the owner that can read and write the issues of this repository only.
- On this Mac: the instance folder, a folder for state, links for the skills, the link `nhctl`, the key of the App in the Keychain, and a section in the global instructions of their agents. That section also
  lets the agent that made a pull request merge it after the owner has approved this merge on an issue. The owner can keep every merge to themselves.
- In Orca, with an operator bot: automations of this bot. The text of issues and comments goes through Orca Cloud, which can keep it for up to 7 days.
- What only the owner can do: make and install the App, sort two views and check the workflows of the board, make the bot, paste the address of the webhook, and answer the question of the final check. With a
  bot, that check waits for the next full hour.
- They can stop at any time. Every step shows its own plan first and needs its own yes.
- The smallest version has no operator bot. The repository, the board and the App are always needed. Without a bot, the section in the instructions can be left out too (`rules_left_out`): then the owner tells the agent in each session to use needs-human.
  With a bot, the section is needed, because the final check does not start without it and the automations stay off. It can stand in the instructions of the one project instead. When the text of questions may not be on GitHub, needs-human is not for this owner or this project. Say so.

**2. Look yourself** before you ask: the login and the scopes (`gh auth status`), the time zone (`readlink /etc/localtime`), which of `claude`, `codex` and `orca` are there (`command -v`), and which instruction files exist
and where they lead (`ls -l ~/.claude/CLAUDE.md ~/.codex/AGENTS.md ~/.agents/AGENTS.md`). With Orca: `orca bot list --json`, `orca repo list --json`, `orca terminal list --json`. Say what you found, and ask only for what
you cannot see. What you see is a proposal, not an answer: a bot or a project that is there is not chosen yet.

**3. Talk about the choices,** one or two in a message, in this order. For each one, say what is different with each option, what you recommend for this owner, and why. Leave out a question that an earlier answer has
settled. When the owner does not know, propose your recommendation and wait for a yes. Silence, or an answer to another question, is no yes.
"Decide for me" is not a yes to something that they have not seen: name your choice and its consequence, and ask. This goes above all for the text in Orca Cloud, the first project and the global instructions.

| Choice | What is different | Recommend |
| --- | --- | --- |
| Operator bot, or none | With one, answers on GitHub are noticed, recorded and brought to the session that asked, and an hourly check updates the tool and the board. It needs Orca and a few more steps of the owner. Without one, the owner tells the agent that they have answered, and runs `board sync` and `self-update` by hand | with one, when the owner uses Orca already and the text of the issues may go through Orca Cloud. Otherwise without. A bot can be added later |
| New bot, or one that is there (only with a bot) | A bot of its own keeps the messages of the automations apart from other work, and can be deleted together with needs-human. One that is there saves a bot, but the runs and results appear in its Chat too | a new one. The present one only when the owner does not want another bot |
| Automatic updates of the tool, or by hand (only with a bot) | Automatic: the hourly check brings every new version, so fixes come at once, but new code of this repository runs on this Mac without a look at it. By hand: the bot tells the owner once about each new version, and updates when they say so. They can look at the changes first, but fixes come later. By hand is `plan settings --set update.automatic=false` | automatic, the default. It can be changed later |
| First project | One agent in one folder is registered, and the sessions in this folder and below it file their questions from now on. Worktrees elsewhere have to be added to the Registry. Every registered agent can read all issues of the repository | one project that the owner works on now and whose agent asks often. No project whose questions the others must not see. To leave a project out is no lock: its agents read the global instructions too, so propose a line of the owner that forbids needs-human there. More projects after some days |
| File for the rules | only the file is chosen now. What stands in it is talked about at the step `rules` ([The global instructions](#the-global-instructions)), or now if the owner asks | the file that all their agents really read |
| Language of the issues | `en` or `ko`: the texts that nhctl writes, and the forms. The operator bot can write in another language (`operator.language`). The output of nhctl is always English | the language in which the owner reads fastest |

**4. Propose the other values** instead of asking for each one:

- the owner (the login of `gh`) and the name of the issue repository, such as `inbox`
- with a new bot, its name, such as `Operator`
- the instance folder, outside of any other repository
- the time zone
- the project: key (short, in lower case), name, the folder in which its agent works, and the engine (`--engine codex` for Codex). With Orca also the name in `orca repo list` and the title of the terminal: `title` in
  `orca terminal list --json`. Exactly one terminal may have this title in this folder (`worktreePath`). When the agent has no terminal there yet, or only one with a general title such as `zsh`, propose a title such as
  `<key>-main`. It goes into the summary. After the yes to that, the owner gives it in Orca, or you do after a yes of its own: `orca terminal rename --terminal <handle> --title "<title>"`

Look whether these names are free: `gh repo view <owner>/<name>` and `ls -d <instance-dir>` find nothing. When something from `docs/manual/en/install.md`, "What you need", is missing, such as the scope `project`, the name and address of git
or Python, put it into the summary. It comes first after the yes, and it is no reason to stop the talk. Give the owner the whole command, and say where to run it and how to go on. For the scope `project`: `gh auth refresh -s project` in a terminal window of their own,
because it asks there and in the browser. They may do that at once. Then they come back to this session and say so, and you look with `gh auth status` whether `project` is among the scopes. When they have to stop here, tell them that nothing has been changed and that the same text begins the talk again in a new session.

The owner may name more values, for a trial or because a name is taken. Use each one where it belongs. Do not ask for them otherwise:

| Value | Where |
| --- | --- |
| title of the board | `plan board --title "<title>"` |
| name of the App | `nhctl setup app --name <name>`. The owner runs it, so give them the whole line |
| item in the Keychain | `plan settings --set github_app.keychain.service=<name>`, before the App is made |
| text before the names of the automations | `plan settings --set operator.automation_prefix=<text>`, before `webhook` |
| branch of the tool | `plan settings --set update.tool_branch=<branch>`. It has to be the branch of the tool folder |

**5. Say what is hard to change later,** before the summary:

| Value | When the owner changes their mind |
| --- | --- |
| language, time zone, file for the rules | any time: `plan settings --set ...`, then `status` names the steps to repeat. From `en` to `ko`, add `--unset operator.language`, or the bot goes on writing in English. When the file for the rules changes, the section in the old file stays until somebody deletes it |
| title of the terminal, name in Orca | any time, by hand in the Registry. Then commit and push |
| automatic updates of the tool | any time: `plan settings --set update.automatic=false` (or `true`), then `automations` and `rules` again |
| no bot now, one later | any time ([install.md, "Without an operator bot"](../../docs/manual/en/install.md#without-an-operator-bot)). Then `status` names what is left, in this order: `forms`, `watches`, `rules` and the steps of the bot. When there was a bot before, its steps may be `done` while the automations are off: turn on the webhook of the App again and begin another final check in any case (`plan trial --new`). It does not turn on automations made by hand: ask the owner which of them they still want, and have them turned on after the check. When the section was left out, `--unset rules_left_out` belongs into the same command as `--set operator.bot=<name>` |
| another bot | free before the step `bot`. After that: finish or cancel a final check that is running, and turn off and delete the old automations in Orca. Set the new name (`plan settings --set operator.bot=<name>`), then `adopt bot --id <ID>` with a yes of its own. `status` still knows the old automations: it gives the command that forgets each one. Then come new automations, a new address for the webhook and another final check |
| a bot now, none later | any time, in the order of [install.md, "Changing something later"](../../docs/manual/en/install.md#changing-something-later): the automations, also those made by hand, and the webhook are turned off first. Give the owner a list of the ones made by hand, for the day when the bot comes back |
| key of a project | no command changes it. It is in the label, on the board and in the ID of the agents, and issues that are there keep it |
| owner, issue repository, instance folder | free before the step `repository`. With another owner, also set `board.owner` and `github_app.keychain.account`. With another instance folder, there is a file to delete by hand (`~/.config/needs-human/instance`). After that, setup does not move or rename them: another one means a new installation |
| the App | another one only as long as the App has written no issue and no comment in the issue repository. After that, nhctl would not count what the old one has written: issues, decisions, and who has a work request. When nobody can be sure, keep the present one |

**6. Show the summary:** every choice and value (mark what you proposed and nobody has talked about), what the owner has to do themselves, what is decided only at its step (the rules, the check for waiting sessions), and that nothing has been changed so far. Ask whether to begin. Begin only after a clear yes. When something changes, show
the summary again.

A yes to the summary is not a yes to a step. Each step still shows its plan and waits, as in the rules above.

## Every step

1. `nhctl setup plan <step> [options]`.
2. If it says `for a person`, tell the owner where to click, what to choose, and how to see that it is done. Then wait. If it says `blocked`, do what the text says first.
3. If there is a plan, show it: what is made or changed, where, and what else happens with it, such as a push. Leave out nothing that touches a thing that was there before, a
   file outside of the instance folder, or an automation. Say when something is deleted.
4. After the yes: the same command with `apply`, the same options, `--yes` and the ID.
5. Look at what `apply` prints. Go on when the step is `done`. If it stopped in the middle, plan the same step again. It goes on where it was.

`nhctl setup status` shows the whole list at any time, and `next` names the first step that is left. When this talk was summarized, or the owner goes on in another session, read this skill again and begin at [Start](#start): it says whether `nhctl setup status` can be used already. `status` does not know what the owner has decided for the steps that are left:
before they leave this session, give them the summary with what is still open.

## The steps

| Step | What is special |
| --- | --- |
| `settings` | with `--folder` only the first time. Without a bot, `--unset operator.bot` |
| `repository` | makes a private repository and pushes the first commit |
| `project` | the first project, with its agent. Later ones the same way |
| `labels`, `board`, `forms` | the default labels of GitHub stay. The owner may delete them |
| `views` | the owner sorts All and Decisions on the page of the board, because no command can. Give them the clicks and the addresses from `status views`, also the last Save. Then the owner looks at the order of the tabs and at the columns: `confirm views` |
| `workflows` | the owner turns off the built-in workflows on the page of the board: `confirm workflows`. Name each one that `status workflows` shows as on, and ask the owner to go through the whole page too, because that list may not be complete |
| `app` | the owner runs `nhctl setup app` in a terminal window of their own, not in this chat, and says when it is done. Then you plan `app`, and the owner looks whether the App is private: `confirm app-private` |
| `installation` | the owner installs the App for the one repository. For a 404, ask first whether they clicked Save. When the App can use other repositories, never have them taken away: ask whether something works with it there, and if so, or if nobody is sure, do what `status` says: an App for this installation alone, but no other App once the present one has written an issue or a comment in the issue repository, or when nobody can be sure |
| `watches` | if there is a list, go through it with the owner, entry by entry. What is on it is never reported again |
| `skills` | a link with the same name that leads somewhere else stays. Show it |
| `rules` | talk about it first: [The global instructions](#the-global-instructions) |
| `bot` | the owner makes the bot in the Orca app, unless they have chosen one that is there already |
| `webhook`, `automations` | ask whether the owner wants the check for waiting sessions, and add `--with agent-wait` only after a yes. Say before that which sessions it reads and what it keeps (`docs/manual/en/install.md`, step 6). Run them in an ordinary session or in the Home Chat of a bot, not in another chat of the operator bot: Orca may tie the webhook automation to that chat (`docs/manual/en/install.md`, "In which session"). Say before `apply webhook` that each run of this automation also closes the chats of its earlier runs, an hour after they ended: their history stays, and a chat with another title is left alone. For `webhook` the owner copies the address from Orca to the page of the App: give them the name, the bot and the ID of the automation as `status` prints them, and say twice that the address is a secret. Then `confirm webhook` |
| `trial` | see below |

## The global instructions

The step `rules` changes how every agent of this user works, so it gets a talk of its own before `plan settings --set paths.rules_files=<file>`. Tell the owner that you read their files now. That needs no yes. Then put items 1 to 5 into one or two messages.

1. **Find out which file the agents really read.** Claude Code reads `~/.claude/CLAUDE.md`, Codex reads `~/.codex/AGENTS.md`, or `~/.codex/AGENTS.override.md` instead when there is one. Follow links and lines such as `@~/.agents/AGENTS.md`. When both take in one shared file, choose that one,
   and the section stands there once. Otherwise name both files, with `:` between them. When a file does not exist, setup makes it. Say so.
   Setup does not connect a new shared file: Claude Code needs the line `@~/.agents/AGENTS.md` in `~/.claude/CLAUDE.md`, and Codex a link from `~/.codex/AGENTS.md` to it. Show both, and make them only after a yes of their own. `done` does not prove that an agent reads the file.
   When the summary has a file already, check that this is still right.
2. **Read these files,** and those that the agent reads in the folder of the project and in the folders above it: `CLAUDE.md`, `.claude/CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md` and `AGENTS.override.md`. Look for rules that say something else than the section, or the same thing in other words: where an agent asks its questions, who merges pull requests and when, when it may push or
   comment without asking, the language of issues, the use of `gh`. Show each one with its line, and say what would not fit together. A section about needs-human without the marks of setup stops the step.
3. **Explain the section** in the language of the owner. Read `skills/needs-human-operator/templates/agents-md-section.md` first. At least:
   - for which projects it is meant (setup takes them from the Registry), and that agents of other projects read it too
   - that the section itself is in English, whatever the language of the issues is
   - what becomes an issue, and when: a question without an answer after 30 minutes (`watch.agent_wait.idle_minutes`), and at once a pull request that only waits for the merge
   - that an answer in a session is recorded in the owner's own words
   - that the agent that made a pull request may merge it after the owner has approved this merge on an issue and the checks have passed

   Offer the whole text. `nhctl setup plan rules` shows every line that it would add, for a new file the whole text. It needs the file in the settings first. The plan of the settings writes nothing into the file.
4. **Settle what does not fit.** When the owner chooses another file here, do item 2 again for it before `plan rules`: what stands in it already, and which files the agent reads or no longer reads because of it. `plan rules` shows the lines that change, not a rule in the same file that says the opposite. The owner decides for each rule. Do not change, move or delete a rule of theirs on your own: show the exact new wording, and write it only after a yes, or let the owner do it.
   "Just make it fit" is not that yes. The owner may answer for several rules at once, when each one is shown. Setup makes no copy before such a change of yours. Offer to make one first, and note the old wording in the talk.
   - Rules of the owner belong outside of the marks. What somebody changes between the marks is replaced at the next `apply rules`.
   - Nothing decides between the section and a rule outside of it that says the opposite. One session may follow the first, another one the second. So the rule outside has to say which one counts, for example "The owner merges every pull
     request. Agents never merge, whatever the needs-human section says." Ask also who marks a pull request as ready, and put that into the line.
   - A rule such as "ask only in the session" stops agents from filing anything. It needs an exception for the projects that use needs-human. "Never push without asking" does not fit together with the merge
     by an agent: before that, the agent brings the latest main into the branch and pushes it. Ask which one counts.
   - When the owner does not want the section in the file for all projects, propose a file as `paths.rules_files` that only this project reads and that is not in its repository. For Claude Code that is `CLAUDE.local.md` in its folder.
     Have Git ignore it: `git rev-parse --git-path info/exclude` names the file for that, also in a worktree. Before `apply rules`, `git ls-files CLAUDE.local.md` has to print nothing and `git check-ignore CLAUDE.local.md` its name. When Git tracks the file already, it is shared, as in the next point. Every other worktree needs a file of its own, and by default Claude Code stops reading `AGENTS.md` there when the project has no `CLAUDE.md`. Codex has no such file: `AGENTS.override.md` takes the place of the `AGENTS.md` beside it.
   - `CLAUDE.md` or `AGENTS.md` of the project itself is a part of its repository: a worktree has it only after a commit, and everybody who can read the repository can read it. The section names **every** registered project with its folders, the issue repository and the
     tool folder, not only this project. Before the first commit, show the whole text, say who can read it, and ask whether it may be shared with them. That is a yes of its own. When a project is added later, `apply rules` writes it into this file too, so ask again before that.
   - When the owner does not want it at all: with an operator bot, say that the installation cannot be finished like this, and let them choose again. Without one, say that agents then file and record only when the owner tells them to in a session. The owner should say there too that this installation has no operator bot, because the skills leave some things to it. The skill `needs-human-agent` also has the rule that an agent merges after an approved merge Approval. To keep merges to themselves, the owner needs a line of their own also without the section. After a yes: `plan settings --set rules_left_out=true` and its `apply`, in place of item 6. Then `status rules` says `left out`. When it says `for a person`, a file seems to have the section still: show the owner which one, and what the step says about it. Setup looks only for the section of this issue repository, and only in the files that it names. Look yourself in files that these take in with `@`, and for a section of an earlier installation. To have the section after all: `--unset rules_left_out`.
5. **Say how to go back.** Before each change of a file that exists, a copy goes into `setup/backup` of the state folder (`~/.local/state/needs-human` by default). To take the section out, delete everything from one mark to the other. Copying the
   old file back also undoes everything that was changed in it since.
6. Then `plan settings --set paths.rules_files=...`, `plan rules` and their `apply`, each with its own yes. Afterwards open a new session and ask whether it has read the section. Sessions that run already do not have it.

## The final check

`nhctl setup plan trial` needs a running session of the project's agent. If this session is that one, say so: the answer will arrive here.

- Before the start, say what will happen: the webhook automation is turned on, an issue is filed, and the owner is mentioned in it. At the end the other automations are turned on.
- After each `apply`, `status trial` says who has to do something. When it is the owner, tell them and wait for their word. When it is the bot, look again after a minute or
  two. Do not ask again and again in between.
- The scheduled check comes at the full hour. Nothing wakes this session after it, and it may leave no message. So before you end your turn, ask the owner to write here after the full hour, for example "go on with the final check". Then look at `status trial`, and plan and apply what is left: only the last `apply` notes that the
  check has passed.
- Do not record the answer of the owner yourself, and do not close the issue. The operator bot has to do it, or the check proves nothing. This also holds when this session is the Home Chat of the operator bot: the webhook starts a run in a chat of its own, and that run does it.
  The hourly check runs in the Home Chat, so do not keep a command running there while you wait for it.
- A comment on the issue is no proof of a delivery. Ask the owner whether the message with this issue and this answer is in the session of the agent, and which run in Orca sent
  it. Then `confirm delivery --run <ID>`.
- If something fails and the owner does not want to go on now, cancel the trial: `nhctl setup plan trial --cancel`, and after a yes `nhctl setup apply trial --cancel --yes --plan <ID>`. The plan alone turns nothing
  off, and `apply` turns off only the automations that the plan lists as a change. One that is "left alone" stays as it is, because somebody changed it in the meantime: the owner looks
  at that one in Orca. When the plan says that nobody can tell who has turned one on, ask the owner about it before `apply`: it is turned off when it is listed as a change, and it
  stays on when it is left alone. Then look with `orca automations list` that the ones listed are off.

## At the end

Tell the owner: the address of the repository and the board, which automations are on, in which file the rules for the agents are, how to answer a question (a comment on the issue,
or in the session of the agent), and that `nhctl setup status` shows later whether everything is still right (with an operator bot, also `nhctl setup health`). Without a bot, one question of the project goes the whole way first, as in `docs/manual/en/install.md`, "Without an operator bot". Mention what they did not want or
what could not be checked.

To remove needs-human, follow "Removing needs-human" in `docs/manual/en/operations.md`. Ask before you delete each thing, and never delete the issue repository or the board on your own: they hold the
decisions.
