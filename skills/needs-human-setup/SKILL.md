---
name: needs-human-setup
description: >-
  Use when the owner wants needs-human installed on this Mac, or an installation checked, finished, repaired or removed, and when
  `nhctl setup status` says that something is left: run install.sh and `nhctl setup` step by step, show the owner what each step would
  change, wait for the answer, and say where to click for the login, the GitHub App, its key and the webhook. Not for filing questions
  (skill needs-human-agent) and not for running needs-human day by day (skill needs-human-operator).
---

# Setting up needs-human with the owner

You run the commands. The owner answers a few questions, agrees to each change, and does what needs a login, a consent or a secret. The
page for this is `docs/manual/en/install.md` in the tool folder. Read it first. `docs/manual/en/setup.md` has the same steps by hand,
troubleshooting and how to remove everything. If this skill says something else, those documents are right.

Speak with the owner in their language. What nhctl prints is English: say in your own words what it means, and give names, addresses and
commands exactly as printed.

## Rules

- **Apply only what the owner has agreed to.** Show the plan, ask, and wait. A yes counts for the plan with this ID. If the ID is another one afterwards, show
  what is different and ask again. For a new repository, the owner may say yes to `labels`, `board`, `views` and `forms` together,
  after you have told them what these make. Every other step gets its own yes.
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
- Install nothing without asking, also not Homebrew, Python or `gh`. `nhctl setup status system` says what is missing and how to get it.

## Start

1. Find the tool folder: a checkout of needs-human on the branch `release`, at a fixed path, outside of any other repository. This skill lies in it
   (`skills/needs-human-setup`). If there is none yet, ask for a path and run `gh repo clone cozyhous/needs-human <tool-dir> -- --branch release`. When the owner names another branch,
   for a trial, stay on that one.
2. Run `command -v nhctl` in the shell of the owner, and `<tool-dir>/install.sh --dry-run`. If something else is called nhctl, stop and show it.
3. Tell the owner what `install.sh` does: it downloads two Python packages into `<tool-dir>/.venv` and makes the link `~/.local/bin/nhctl`. After a yes, run
   `<tool-dir>/install.sh`. If it stops, show what it says, and do not go on. From now on call `~/.local/bin/nhctl` with its path.
4. Run `~/.local/bin/nhctl setup status`. If an instance is there already, go on with the command that it shows beside `next`. Do not start again.
5. For a new installation, ask in one message for:
   - the GitHub login of the owner, and the name of the issue repository. It will be private
   - the instance folder, outside of any other repository
   - the language of the issues (`en` or `ko`) and the time zone
   - whether Orca shall deliver the answers, and then the name of the operator bot. It may be a bot that is there already
   - the first project: key (short, in lower case), name, the folder in which its agent works, and with Orca the name in `orca repo list` and the title of the
     terminal (`title` in `orca terminal list --json`. Exactly one terminal may have it in this folder, which is `worktreePath` there). For another engine than Claude Code, also the engine (`--engine codex`)
   - the file with the global instructions of their agents: `~/.claude/CLAUDE.md` for Claude Code, `~/.codex/AGENTS.md` for Codex, or a file that these take in. Say that every agent of this user reads it, also in other projects

   Suggest what you can see yourself (login of `gh`, time zone of the Mac, folders, `orca repo list`).
6. The owner may name more values, for a trial or because a name is taken. Use each one where it belongs, and repeat all of them before the first `apply`. Do not ask for them otherwise:

   | Value | Where |
   | --- | --- |
   | title of the board | `plan board --title "<title>"` |
   | name of the App | `nhctl setup app --name <name>`. The owner runs it, so give them the whole line |
   | item in the Keychain | `plan settings --set github_app.keychain.service=<name>`, before the App is made |
   | text before the names of the automations | `plan settings --set operator.automation_prefix=<text>`, before `webhook` |
   | branch of the tool | `plan settings --set update.tool_branch=<branch>`. It has to be the branch of the tool folder |

## Every step

1. `nhctl setup plan <step> [options]`.
2. If it says `for a person`, tell the owner where to click, what to choose, and how to see that it is done. Then wait. If it says `blocked`, do what the text says first.
3. If there is a plan, show it: what is made or changed, where, and what else happens with it, such as a push. Leave out nothing that touches a thing that was there before, a
   file outside of the instance folder, or an automation. Say when something is deleted.
4. After the yes: the same command with `apply`, the same options, `--yes` and the ID.
5. Look at what `apply` prints. Go on when the step is `done`. If it stopped in the middle, plan the same step again. It goes on where it was.

`nhctl setup status` shows the whole list at any time, and `next` names the first step that is left.

## The steps

| Step | What is special |
| --- | --- |
| `settings` | with `--folder` only the first time. Without a bot, `--unset operator.bot` |
| `repository` | makes a private repository and pushes the first commit |
| `project` | the first project, with its agent. Later ones the same way |
| `labels`, `board`, `forms` | the default labels of GitHub stay. The owner may delete them |
| `views` | the owner sorts All and Decisions on the page of the board, because no command can. Give them the clicks and the addresses from `status views`, also the last Save. Then the owner looks at the order of the tabs and at the columns: `confirm views` |
| `workflows` | the owner turns off the built-in workflows on the page of the board: `confirm workflows`. Name each one that `status workflows` shows as on, and ask the owner to go through the whole page too, because that list may not be complete |
| `app` | the owner runs `nhctl setup app` in their own terminal and says when it is done. Then you plan `app`, and the owner looks whether the App is private: `confirm app-private` |
| `installation` | the owner installs the App for the one repository. For a 404, ask first whether they clicked Save. When the App can use other repositories, never have them taken away: ask whether something works with it there, and if so, or if nobody is sure, do what `status` says: an App for this installation alone, but no other App once the present one has written issues or decisions |
| `watches` | if there is a list, go through it with the owner, entry by entry. What is on it is never reported again |
| `skills`, `rules` | first set `paths.rules_files`. Before the yes to `rules`, say that the section lets the agent that made a pull request merge it once the owner has approved that merge on an issue, and how the owner goes on merging alone (`docs/manual/en/install.md`, step 5). Afterwards check that the agents really read this file: Claude Code reads `~/.claude/CLAUDE.md`, Codex reads `~/.codex/AGENTS.md`, and each of them may take in another file. Running sessions do not have the new section |
| `bot` | the owner makes the bot in the Orca app |
| `webhook`, `automations` | ask whether the owner wants the check for waiting sessions, and add `--with agent-wait` only after a yes. Say before that which sessions it reads and what it keeps (`docs/manual/en/install.md`, step 6). Run them in an ordinary terminal or session. In a chat of a bot, Orca would tie the automation to that chat. For `webhook` the owner copies the address from Orca to the page of the App: give them the name, the bot and the ID of the automation as `status` prints them, and say twice that the address is a secret. Then `confirm webhook` |
| `trial` | see below |

## The final check

`nhctl setup plan trial` needs a running session of the project's agent. If this session is that one, say so: the answer will arrive here.

- Before the start, say what will happen: the webhook automation is turned on, an issue is filed, and the owner is mentioned in it. At the end the other automations are turned on.
- After each `apply`, `status trial` says who has to do something. When it is the owner, tell them and wait for their word. When it is the bot, look again after a minute or
  two. The scheduled check comes at the full hour. Do not ask again and again in between.
- Do not record the answer of the owner yourself, and do not close the issue. The operator bot has to do it, or the check proves nothing.
- A comment on the issue is no proof of a delivery. Ask the owner whether the message with this issue and this answer is in the session of the agent, and which run in Orca sent
  it. Then `confirm delivery --run <ID>`.
- If something fails and the owner does not want to go on now, cancel the trial: `nhctl setup plan trial --cancel`, and after a yes `nhctl setup apply trial --cancel --yes --plan <ID>`. The plan alone turns nothing
  off, and `apply` turns off only the automations that the plan lists as a change. One that is "left alone" stays as it is, because somebody changed it in the meantime: the owner looks
  at that one in Orca. When the plan says that nobody can tell who has turned one on, ask the owner about it before `apply`: it is turned off when it is listed as a change, and it
  stays on when it is left alone. Then look with `orca automations list` that the ones listed are off.

## At the end

Tell the owner: the address of the repository and the board, which automations are on, in which file the rules for the agents are, how to answer a question (a comment on the issue,
or in the session of the agent), and that `nhctl setup status` and `nhctl setup health` show later whether everything is still right. Mention what they did not want or
what could not be checked.

To remove needs-human, follow "Removing needs-human" in `docs/manual/en/setup.md`. Ask before you delete each thing, and never delete the issue repository or the board on your own: they hold the
decisions.
