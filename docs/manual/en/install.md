# Installing needs-human with the commands

How to set up needs-human with `install.sh` and `nhctl setup`, from an empty account to a running operator bot. An agent can run nearly all of
it while you agree to each change. A few steps are yours alone, because they need a login, a consent or a secret.

[setup.md](setup.md) has the same steps by hand, with the reasons for each value. Read it when a step here stops, or when you want to do one yourself. What comes after the installation
is in [operations.md](operations.md), and how it all works together in [how-it-works.md](how-it-works.md).

- Never write the webhook URL, the private key of the App or a token into a document, an issue, a chat or a file. No command here asks for one in a chat.
- `<...>` in a command is a placeholder. Replace it with your value.

## What you need

- macOS with the Command Line Tools (`xcode-select --install`), and Python 3.11 or newer, for example from Homebrew.
- `gh`, logged in as the owner, with the scopes `repo` and `project`: `gh auth login`, then `gh auth refresh -s project`. Run both in a terminal window of your own, because they ask you there and in the browser. `gh auth status` shows the scopes.
- `git` with your name and email address for commits.
- Orca, when answers are to be delivered automatically. Without it, see [Without an operator bot](#without-an-operator-bot).
- A folder in which the agent of your first project works, and that agent. With Orca: a terminal of that agent with a fixed title.

Decide before you start. With an agent you decide this together, and it proposes the values that it can see:

| Value | Example |
| --- | --- |
| name of the issue repository. It will be private | `alice/inbox` |
| the folder for the tool and the folder for the instance (the checkout of the issue repository). Both outside of any other repository | `~/work/needs-human`, `~/work/inbox` |
| language of the texts in the issues, `en` or `ko` | `en` |
| time zone of the operator bot | `Europe/Berlin` |
| name of the operator bot in Orca. It may be a bot that you have already | `Operator` |
| the file in which your agents read their global instructions. Claude Code reads `~/.claude/CLAUDE.md` and Codex `~/.codex/AGENTS.md`, for every project of this user. Both can use one shared file: [setup.md, step 7](setup.md#7-rules-for-the-agents) says how | `~/.claude/CLAUDE.md` |

## With an agent

Clone the tool, if you have not done that yet, and tell an agent to go on, in an ordinary session or in the Home Chat of a bot ([In which session](#in-which-session)). It reads the skill `needs-human-setup`, which follows this page:

```bash
gh repo clone cozyhous/needs-human <tool-dir> -- --branch release
```

```text
Help me install needs-human. The tool is in <tool-dir>. Read skills/needs-human-setup/SKILL.md there and follow it.
Begin with the talk: what it changes, what I have to decide, and what you recommend. Change nothing before I agree.
```

1. The agent says what the installation makes on GitHub, on this Mac and in Orca, and what you have to do yourself. It looks at what is there, and changes nothing yet.
2. You go through the choices together: an operator bot or none, a new bot or one that is there, automatic updates of the tool or not, the first project, the file for the rules, the language. The agent says what is different and what it recommends. It also says what is hard to change later.
3. It sums up what you have decided. The installation begins after your yes.
4. Each step still shows what it would change and waits for a yes of its own. The section for the global instructions gets a talk of its own: the agent reads your file, shows you rules that do not fit together with the section, and changes none of them by itself.

The agent tells you where to click when something is yours to do. It must never see the key of the App or the webhook URL.

When something from [What you need](#what-you-need) is missing, such as the scope `project`, the agent names the command for it. Run it in a terminal window, tell the agent that it is done, and go on in the same session. `nhctl setup status` cannot help before `install.sh` has run, and you do not need
it for this. When that session is gone, give the text above to a new one. Before your yes to the summary, the agent has changed nothing.

### In which session

The agent has to run on this Mac.

| Session | What can be done there |
| --- | --- |
| an ordinary session of a coding agent, in a terminal or in a workspace of Orca | everything. This is the best place |
| the Home Chat of a bot in Orca | everything, also when this bot becomes the operator bot |
| another chat of the operator bot | everything except the steps `webhook` and `automations` in [step 6](#6-the-operator-bot-and-its-automations). Do these two in one of the sessions above |

- **Some commands are yours in every session.** Run `gh auth login`, `gh auth refresh`, `nhctl setup app` and `nhctl setup import-key` in a terminal window of your own on this Mac, not in the chat.
- **Why not another chat of the operator bot:** every run of the webhook automation has to begin a new chat. According to the help of Orca (`orca automations create --help`), an automation can run in the chat in which it was made instead, when that is not the Home Chat. `nhctl setup` uses this command too, so do both steps where this cannot happen.
  `nhctl setup` asks Orca for a new chat for each run. Right after making the automation, it looks where the automation runs and where the results go. When one of the two is not as asked, it turns the automation off and the step stops. Then plan and apply the same step again in one of the other sessions.
- **What is different in the Home Chat of the operator bot:** the hourly check runs in this chat, and so does the check for waiting sessions. Once they are on, their messages can come between those of the installation. And the agent in this chat is the operator bot itself. In the [final check](#7-the-final-check), it leaves your answer to
  the run that the webhook starts.
- **A new operator bot does not have to exist yet.** You make it in step 6. Until then, use an ordinary session or the Home Chat of a bot that you have already.
- **You can go on in another session at any time.** After step 1, `nhctl setup status` shows there what is done and what is next. What you have decided for later steps is only in the talk, so take the summary with you.

## How the commands work

| Command | What it does |
| --- | --- |
| `nhctl setup status [<step>]` | how far the installation is. It changes nothing and ends with 1 while something is left |
| `nhctl setup plan <step>` | what the step would change: every target, the value now and the value after. It changes nothing and prints the ID of this plan |
| `nhctl setup apply <step> --yes --plan <ID>` | carries out exactly this plan. When something has changed since then, it stops, and you plan again |
| `nhctl setup adopt <what> --id <ID> --yes` | uses something that exists already, after you have looked at it |
| `nhctl setup confirm <what> --yes` | notes what you have seen on a screen and no command can read |

- Options of `plan` belong to `apply` too. Give both the same ones.
- Commands that change something run one at a time for each macOS user, also those of another instance. While one runs, the next one stops at once with `Another command of setup has not ended yet`.
  `nhctl setup app` is one of them, for as long as it waits for the browser. Setup keeps an empty file for this, `~/.config/needs-human/setup.lock`. It is always there, so it does not mean that a command is
  running. All instances of the user share it: leave it there, also after a trial.
- The states are `done`, `to do`, `for a person`, `waiting` (something else has to happen first, such as the next hourly check), `blocked` (another step comes first, or something has to
  be corrected), `left out` (not needed here) and `unknown` (it could not be read, for example without a network).
- **You can stop at any time.** The state is always read from GitHub, Orca and the files, so `status` knows where you are, and the same step goes on where it stopped.
- **Nothing of others is replaced.** A repository, board, automation, link, Keychain item or section with the same name that setup did not make stops the step. The text says what it found
  and how to go on.
- Changes of files in the instance folder are committed and pushed to the issue repository, one commit for each step. Changes that you have not committed stop the step.
- What is no secret (App ID, board number and so on) is in `config/instance.yaml`. The IDs of the bot and the automations, and what you confirmed, are in `setup/record.json` of the state
  folder.

## 1. nhctl

Look first whether your shell knows the name already:

```bash
command -v nhctl
```

It has to print nothing, or the whole path of `~/.local/bin/nhctl` when you have run `install.sh` before. When it prints another path, an alias or a function, stop here. Everything below would call that one.
What to do then is in [setup.md, step 5](setup.md#5-installing-nhctl). Otherwise:

```bash
<tool-dir>/install.sh && ~/.local/bin/nhctl setup status
```

`install.sh` makes a Python environment in `<tool-dir>/.venv`, downloads the packages `cryptography` and `PyYAML` into it, and links `~/.local/bin/nhctl`. `--dry-run` only says what it would do. When
something else is in the way, it changes nothing and says what that is, and `status` does not run. Do not go on before that is solved. When it says that `~/.local/bin` is not in `PATH`, add it
to your shell profile. Then run `command -v nhctl` in a new terminal: it has to print the whole path of `~/.local/bin/nhctl`. Until then, write `~/.local/bin/nhctl` in the commands below.

`status` lists all steps. The first two, `install` and `system`, have to be `done`. For everything that is missing, they say how to correct it.

## 2. Files, repository, first project

Here and in all later steps, read what a `plan` line prints. Then run the same line with `apply` instead of `plan` and `--yes --plan <ID>` at its end. So run the lines of a block one by one, not the block as a whole:

- `plan` prints an ID only when there is something to change. Without one, there is nothing to apply.
- `for a person` means that it is your turn. Do what the text says, look at the result, and only then run the `confirm` line. `apply` ends with 1 there, although it did its part: that is no error.
- With `waiting`, look again later.

For example, `nhctl setup plan board --title "My questions"` is followed by `nhctl setup apply board --title "My questions" --yes --plan <ID>`. Put paths and titles with spaces in quotes.

```bash
nhctl setup plan settings --folder <instance-dir> --set owner=<owner> --set repository=<repo> \
  --set language=<en or ko> --set timezone=<Area/City> --set operator.bot=<bot>
nhctl setup plan repository
nhctl setup plan project --key <key> --name "<name of the project>" --folder <folder of its agent> \
  --orca-repo <name in orca repo list> --terminal-title <title of its terminal>
```

- `<repo>` is the owner and the name, as in `alice/inbox`. The settings and the Registry, with the paths of your folders and the title of the terminal, are committed to this private repository.
- `settings` writes the settings, the Registry and `~/.config/needs-human/instance`, which names the instance folder for every nhctl of this user. All keys that you can set are in
  [templates/instance/config/instance.yaml](../../../templates/instance/config/instance.yaml).
- With an item in Orca in which the operator bot shall keep its log, add `--set operator.log_item="<item>"`. Without it the bot keeps its log in its chat.
- The hourly check of the operator bot updates the tool by itself. To look at a new version before it runs on your Mac, add `--set update.automatic=false` ([what is different](operations.md#automatic-updates-of-the-tool)).
- `repository` makes the private repository and the first commit.
- `project` adds a project with one agent, `<key>:claude:main`. `--engine` and `--role` change the last two parts: for Codex, add `--engine codex`. `<key>` is a short name of your choice, and a GitHub repository of the project is not needed.
  `orca terminal list --json` shows the title of each terminal (`title`) and its folder (`worktreePath`). Exactly one terminal may have this title in this folder, or answers cannot be delivered. The options for issues of the project's own repository are in
  [operations.md, "Adding a project"](operations.md#adding-a-project).

## 3. Labels, board, forms

```bash
nhctl setup plan labels
nhctl setup plan board
nhctl setup plan views
nhctl setup confirm views --yes
nhctl setup confirm workflows --yes
nhctl setup plan forms
```

Two of them need your eyes on the page of the board. `nhctl setup status views` and `nhctl setup status workflows` have the addresses.

- **Sort two views first:** GitHub does not let a command sort by Updated, so All and Decisions come without their sort. `status views` has the address of each. On its page: View → Sort by → Updated twice (the
  first click sorts ascending, the second one descending) → Save view → Save in the window "Save display options for …?". Without this last Save nothing is saved, and `status` goes on asking for it.
- **Before `confirm views`:** the seven tabs are in the order that `status` names, Needs me first, and the tables show the five fields after the title (Decisions may show Updated too, because of its sort). Drag what is not. GitHub does not say how
  the tabs are ordered.
- **Before `confirm workflows`:** every workflow is off except Auto-add to project and Auto-archive items. You may turn on these two, but you do not have to. GitHub turns on some of them for a new board, and which ones can change. `status workflows` names all that
  GitHub lists as on. Go through the page too, because that list may not be complete. Left on, they put cards on the board or move them, and board sync would take that for you. How to set the two useful ones is in
  [setup.md, "Built-in workflows"](setup.md#built-in-workflows).

## 4. The GitHub App

This part is yours, in your own terminal. An agent must not run it, and the command refuses to run without a terminal:

```bash
nhctl setup app
```

It opens your browser. Log in as the owner and click the button, then Create GitHub App. The App gets the permission to read and write issues. GitHub adds reading the metadata of the repository, and there is nothing else. Its private key goes straight into the Keychain. It is never
shown and never in a file. Then go on, also through the agent:

```bash
nhctl setup plan app
nhctl setup confirm app-private --yes
```

- **Before `confirm app-private`:** the page that `status` names, Advanced, has the button "Make public". So the App is private, and nobody else can install it.
- If the browser does not come back to the command, or the Keychain refused the key: the App may be there already. Do not make a second one. `nhctl setup status app` says where to look. Open the App, click
  Generate a private key, and give the downloaded file to `import-key`. Then delete the file, and on the page of the App the key that got lost.
- Give needs-human an App of its own. Do not use one that works for something else: its permissions, its repositories and its webhook would have to change, and the other thing would stop.
- To make the App in the browser yourself, run `nhctl setup app --manual`. It prints an address with the values filled in. The key comes with `import-key` then:

  ```bash
  nhctl setup import-key <downloaded file>.pem --app-id <App ID>
  ```

Now install the App. `nhctl setup status installation` has the address: Install, your account, **Only select repositories**, the issue repository, Install. Then:

```bash
nhctl setup plan installation
```

This finds the installation, writes its ID into the settings, and tries `nhctl whoami` in the folder of every agent and `nhctl issue list`. If GitHub answers 404 or the repository is missing, look at Repository access on the page of
the installation first: a changed choice counts only after you clicked **Save**.

The step accepts only an App that can use the issue repository and no other. When it names other repositories and something works with the App there, do not take them away from it.

**When the issue repository has issues already,** do not change to another App either. nhctl counts only the decisions and issues that the App of the settings has written, and no command moves them to another App. As long as
nhctl works with the present App, go on with it, and this step stays open. The way below is only for an App that has written no issue and no comment there.

**In a new installation,** make an App for this installation instead. The present App and its key stay as they are:

1. A new name for the Keychain item: `nhctl setup plan settings --set github_app.keychain.service=<new name>`, then the `apply` for it.
2. In your own terminal: `nhctl setup app --again --name <name of the new App>`. When you make it by hand, add `--manual`.
3. Go on with `nhctl setup plan app` as above, and install the new App for the issue repository only.

From here on you can file, read and record.

## 5. Watches, skills, rules

```bash
nhctl setup plan watches
nhctl setup plan skills
nhctl setup plan settings --set paths.rules_files=<file with your global instructions>
nhctl setup plan rules
```

- `watches` sets the point from which the hourly check of the operator bot looks for decisions, late comments and work requests. It has nothing to do with watching a repository on GitHub. In a new repository there is nothing to lose. In one that was used before, it lists every decision, late comment and work request that would
  count as handled, up to the newest 1,000 issues and 200 work requests. Go through this list. Only when nothing on it is still needed, plan again with `--restart-from-now`.
- `skills` links the skills for Claude Code and Codex. A link with one of these names that leads somewhere else stays, and the step says where it leads.
- `rules` puts a section into the global instructions of your agents, between two marks. Everything outside of them stays. Later changes of the settings show up as a difference, and
  `plan rules` brings the section up to date. An agent reads it when its next session starts: open one in the folder of the project and ask whether it has read the needs-human section. Several files are separated with `:`.
- **To take the section out again,** delete everything from the line `<!-- needs-human rules: <repo> -->` to the line `<!-- end of needs-human rules: <repo> -->`. Before each change, `rules` puts a copy of the file into the folder `setup/backup` of the state folder, by default `~/.local/state/needs-human/setup/backup`.
  The name of a copy begins with the time. Copying it back also undoes everything that was changed in the file since then. What you write between the two marks is replaced at the next `apply`, so keep your own rules outside of them.
- **Before you agree to `rules`:** the section also lets the agent that made a pull request mark it as ready and merge it, once you have approved exactly this merge on an issue and the checks have passed. The agent may bring in the latest main and solve conflicts for that.
  To go on merging yourself, write a line of your own into the same file, outside of the marks, such as "The owner marks every pull request as ready and merges it. Agents never do either, whatever the needs-human section says."
- `plan rules` shows every line that it would add or take out. For a new file, that is the whole text.
- With an operator bot, the final check does not start before `rules` is done. If the file for all projects is not to have the section, name one that only the sessions of the project read and that is not in its repository. For Claude Code that is `CLAUDE.local.md` in its folder, which you have Git ignore (`git check-ignore CLAUDE.local.md` prints its name then). Look first whether it has rules already that say something else than the section. Every other worktree needs a file of its own, and by default Claude Code stops reading `AGENTS.md` there when the project has no `CLAUDE.md`.
- **`CLAUDE.md` or `AGENTS.md` of a project is shared** with everybody who can read its repository, and a worktree has it only after a commit. The section names every registered project with its folders, the issue repository and the tool folder. Read the whole text before you commit it there, and again when you add a project.

## 6. The operator bot and its automations

Create the bot in the Orca app, with the name from the settings, on this Mac, unless you use one that is there already. `orca automations trigger-options --bot <bot>` has to list `webhook.call`, and the bot has to be able to run `nhctl`, `gh` and `orca`. Then:

```bash
nhctl setup plan bot
nhctl setup plan webhook
nhctl setup confirm webhook --yes
nhctl setup plan automations
```

- All automations are made **turned off**. The last step turns them on. The webhook automation then runs for each of your comments and each issue that you change. The hourly check runs at every full hour: it updates the tool folder from the branch `release` (unless `update.automatic` is false) and the instance folder from `main`, which also
  brings new versions of the skills, then syncs the board and looks for what was missed. Every run of the webhook automation has a chat of its own, and closes the chats of its earlier runs an hour after they ended. Their history stays in Orca.
- **Before `confirm webhook`:** in Orca, open the automation with the name, the bot and the ID that `status webhook` shows, click **Copy URL**, and paste the address into the page of the App (General, Webhook URL). Check Active and click Save changes. Then, under
  Permissions & events, check Issues and Issue comment under Subscribe to events, and click Save changes. The address is a secret: everybody who has it can start runs. Do not paste it anywhere else, also not into a
  chat with an agent.
- Optional: `nhctl setup plan automations --with agent-wait` also makes a check every 10 minutes for sessions that wait for your answer, and has their questions filed. It covers all workspaces of the project in Orca, also those that are not registered. It keeps the last
  messages of the sessions that it reports in the state folder, and the bot may read more of such a session ([watches.md](watches.md#sessions-that-wait-for-an-answer-optional)).
- The other optional automations (changes of project issues, new issues, upstream fixes) are made by hand, as in [watches.md](watches.md). Only some of them need the
  GitHub connection of Orca.

## 7. The final check

One decision goes the whole way: an agent files it, you answer, the operator bot records the answer and brings it back to the agent. Only then are the other automations turned on. Have a session of the agent of
your project running. Setup files this question itself, so the check does not show whether your agents have read the rules: ask a new session about that, as in step 5.

```bash
nhctl setup plan trial
```

Run `plan` and `apply` again after each part, until `status` says `done`. In between, `status` says what it waits for:

1. The webhook automation is turned on, and nothing else.
2. You send the `ping` again: on the page of the App, Advanced, Recent Deliveries, Redeliver. When GitHub lists no `ping` any more (it keeps them for three days), go on with `--no-ping`.
3. An issue with a small question is filed in the name of the agent, and you are mentioned.
4. You answer with a comment, in plain words. Do not close the issue.
5. The operator bot records the answer. Look into the session of the agent: the message has to be there, with this issue and this answer. In Orca, find the run that sent it, and confirm both:

   ```bash
   nhctl setup confirm delivery --run <ID of the run> --yes
   ```

6. The other automations are turned on. Now wait until each of them has run on its schedule. For the hourly check that is the next full hour, so it can take up to an hour. A run that you start by hand does not count. When they have read everything, run `plan` and `apply` a last time. This notes that the trial has passed.

If a part fails and you do not want to go on, cancel the trial. `plan` alone turns nothing off, so run the `apply` line that it shows:

```bash
nhctl setup plan trial --cancel
nhctl setup apply trial --cancel --yes --plan <ID>
```

This turns off the automations that the trial has turned on. It names each one that it leaves alone, because it was on before or somebody has changed it since then. Look at that one in Orca. When the trial was stopped just as it
turned one on, the plan says that nobody can tell who has turned it on: the owner decides about that one before `apply`, which turns it off only when the plan lists it as a change. Closing the issue of the trial is up to you.

Later, with an operator bot, `nhctl setup health` tells whether the last hourly check has read everything. It ends with 1 when it has not, and names what. It covers the update of the folders, the board, the three watches of the hourly
check and the check for waiting sessions. It does not cover the optional watches that you made by hand: [watches.md](watches.md) says where they leave their errors.

## Without an operator bot

Without Orca you can file, read and record, and nothing is forwarded by itself. Use this block in step 2. For Codex, add `--engine codex` to its last line:

```bash
nhctl setup plan settings --folder <instance-dir> --set owner=<owner> --set repository=<repo> \
  --set language=<en or ko> --set timezone=<Area/City> --unset operator.bot
nhctl setup plan repository
nhctl setup plan project --key <key> --name "<name of the project>" --folder <folder of its agent>
```

The steps `watches`, `bot`, `connectors`, `webhook`, `automations` and `trial` are `left out` then, and the section for the global instructions says that you do by hand what the bot would do. What that is, is in
[setup.md, "Without Orca"](setup.md#without-orca). The installation is complete when `nhctl setup status` shows only `done` and `left out`. To do without the section in the instructions, run `nhctl setup plan settings --set rules_left_out=true` in place of the last two lines of step 5. Then `rules` is `left out` too, and you have to tell the agent of the project in each session that it may use needs-human and that there is no operator bot. The skill `needs-human-agent` lets an agent merge after an approved merge Approval. If you want to do every merge yourself, say that too, or keep a line about it in your instructions.
When the usual instruction files or those that setup knows still have the section, `status rules` names them and says what to do. It does not look into files that these take in with `@`, or into other folders for the instructions, such as one in `CLAUDE_CONFIG_DIR`: look there yourself. With `--unset rules_left_out` the step is open again.

There is no final check, and `nhctl setup health` has nothing to look at: it says so and ends with 0. Instead, send one question the whole way. In a new session of the project, `nhctl whoami` shows the ID of the agent. Have it file a small choice from the project as a Decision and ask you to decide, for example whether dates are shown with numbers or with the name of the month, without changing anything. It is in the view Needs me of the board. Answer with a comment, and ask the session to read it and to record it as your decision. After that, `nhctl decision show <name of the issue repository>#<number>`, such as `inbox#1`, shows the issue as closed, with your answer as the current record.

To add a bot later, first add what the project has no values for yet, and commit and push it: `orca.repo` and `orca.root` of the project in `registry/projects.yaml`, and `orca.terminal_title` of the agent in `registry/agents.yaml`. Then set `operator.bot`, and `status` names what is left. That includes `forms`, because the forms say something else with a bot. When you have left out the section, add `--unset rules_left_out` to the same command: with a bot it is needed.
When the installation had a bot before, turn on the webhook of the App again, with the events Issues and Issue comment. `status` may show the steps of the bot as `done` although their automations are off, because it knows them from before. So begin another final check in any case: `nhctl setup plan trial --new`. At its end it turns on the hourly check and, if there is one, the check for waiting sessions. Automations that you made by hand stay off: turn on in Orca the ones that you still want, and look with `orca automations list` that they are on.

## When a step stops

| What it says | What to do |
| --- | --- |
| something exists already that setup did not make | Look at it. When it is the right one, for example from an installation by hand: `nhctl setup adopt <what> --id <ID> --yes` with the ID that it shows. Otherwise choose another name in the settings |
| setup started to make something and cannot find it | The request may still be on its way. Look at the place that it names, a few minutes later. Only when it is certainly not there: run the command that `status` shows. It ends with `--not-made <mark> --yes` and forgets only this one try |
| Orca has no automation with this ID any more | When somebody deleted it on purpose: run the command that `status` shows. It ends with `--not-made <ID> --yes` and forgets only this ID. It also prints the next command, which makes a new one (for the check for waiting sessions: `nhctl setup plan automations --with agent-wait`). Or take over another one with `adopt`. A new webhook automation has a new address |
| an automation is not tried yet | It was made or taken over after the trial had passed, so it is off, or nobody knows whether it works. `nhctl setup status trial` says what comes first: a step that is not done, or other scheduled automations to turn off in Orca. Then begin another trial: `nhctl setup plan trial --new`. It turns on all of them at its end |
| this instance has another automation or bot than when the trial began | The trial only tries what was there when it began. Cancel it (`nhctl setup plan trial --cancel`, then the `apply` that it shows) and begin another one. While a trial is open, `adopt` does not take over a bot or an automation |
| this command asks for something else than the change that was begun | Finish the change first: plan the step without options. The plan shows all of it. Or forget it with `--drop-change --yes` |
| a change is not on GitHub yet, and the branch went on | Bring the instance folder and GitHub together with git. Then plan the step again. When the change is not needed any more: `apply` with `--drop-change --yes`. It only forgets the note. The files stay as they are |
| a file has changes that are not committed | Commit them or take them back, then plan again |
| there is a Keychain item with another key | Nobody can tell whose key it is, so it is left alone. Choose another name: `nhctl setup plan settings --set github_app.keychain.service=<name>` |
| a baseline of the watches is missing or damaged, but there was one before | Put the state folder back from a backup, if you have one. What waited in it is lost otherwise. Without a backup go through the list of `plan watches` |

Everything else is in [operations.md, "Troubleshooting"](operations.md#troubleshooting).

## Changing something later

- **Another project:** `nhctl setup plan project --key <key> ...`. It adds the label and the option of the board too. Then plan `forms` and `rules`.
- **A setting:** `nhctl setup plan settings --set <key>=<value>`. Then `nhctl setup status`: it names every step whose result does not fit the settings any more.
- **To give up the operator bot:** cancel a final check that is still open. Turn off the automations that `nhctl setup status webhook` and `nhctl setup status automations` show in Orca, and the ones that you made by hand ([watches.md](watches.md)): they are only in `orca automations list`. Note which ones you turned off, in case the bot comes back. Turn off the webhook on the page of the App.
  Then `nhctl setup plan settings --unset operator.bot`, and plan `forms` and `rules` again. From then on, [setup.md, "Without Orca"](setup.md#without-orca) says what you do by hand.
- **After an update of the tool:** `nhctl setup status` shows when a prompt, a form or the section has changed.
- **A new key for the App**, because the old one is lost or somebody else may have it: when the Keychain still has the old one, first choose a new name for the item with
  `nhctl setup plan settings --set github_app.keychain.service=<name>`. Generate a key on the page of the App, run `nhctl setup import-key <file>.pem`, and delete the downloaded file and the old key on that page.
