# Setting up needs-human

How to set up needs-human by hand, step by step, with a check for each step. After that: how it all works together, how to add a project, what to do when something does not work, and how to
remove it. The design and its rules are in [design.md](../../design.md), the commands of nhctl in [commands.md](commands.md), and the procedures for running it in the skills in `skills/`.

For a new installation, start with [install.md](install.md). There, `install.sh` and `nhctl setup` do steps 1 to 10 with you, except for what needs a login, a consent or a secret. This page is for a step
that you want to do yourself. You can mix both ways: `nhctl setup status` looks at what is there, whoever made it, and `nhctl setup adopt` takes over a repository, a board, a bot or an automation that you
made by hand.

- Never write the webhook URL, the private key of the App or a token into this document, an issue, a chat or a file.
- `<...>` in a command is a placeholder. Replace it with your value from the table below.

What you need to know before you start:

- The **owner** is the person who answers the questions and decides, usually the one who sets this up. The **operator bot** is a bot in Orca that
  notices the answers, forwards them to the agents and keeps the board up to date.
- Only macOS is supported, because the key of the App is kept in the macOS Keychain.
- The operator bot and its automations need Orca. Without Orca you can still file, read and record with nhctl, but nothing is
  forwarded automatically. What you leave out and do yourself then is under [Without Orca](#without-orca) in step 1.
- Orca's GitHub connection and its webhooks go through Orca Cloud. The body of a webhook can be kept there for up to 7 days.
- GitHub Free has no branch protection and no rulesets for private repositories. needs-human does not rely on them.
- In an organization, installing the App and connecting Orca may need the approval of an administrator. The board may belong to a personal account or to an
  organization, and nhctl uses it with the `gh` login of the owner in both cases. So far nhctl has been used only with boards of personal accounts.

## Placeholders and settings

There are two folders. The **tool folder** is a checkout of this repository. The **instance folder** is a checkout of the private repository that
holds your issues (the issue repository). Everything that differs between environments belongs in the instance folder. Do not change
files in the tool folder.

The values are collected in one file, `config/instance.yaml` of the instance folder. The commands of step 2 make it as a copy of
[templates/instance/config/instance.yaml](../../../templates/instance/config/instance.yaml), and you fill it in there. Some values come up only in the steps
below (board number, App ID, Installation ID). Fill them in as soon as you have them. nhctl, the scripts of the skills and the templates read this
file. Once every placeholder is filled in (after step 4), `nhctl config show` prints the values.

| Placeholder | Meaning | Key in `instance.yaml` | Example |
| --- | --- | --- | --- |
| `<owner>` | GitHub login of the owner | `owner` | `alice` |
| `<repo>` | the issue repository (`owner/name`). Issues are written `<repository name>#<number>` | `repository` | `alice/inbox` |
| `<board>` | number of the Projects board in the account `board.owner`, normally the owner's | `board.number` | `1` |
| `<app-slug>` | name of the GitHub App in the address of its settings page, `https://github.com/settings/apps/<app-slug>` (step 4) | `github_app.slug` | `alice-needs-human` |
| `<keychain-item>` | Keychain item that holds the private key of the App | `github_app.keychain.service` | `needs-human-app-key` |
| `<keychain-account>` | account of this Keychain item, normally the owner | `github_app.keychain.account` | `alice` |
| `<operator-id>` | Agent ID of the operator bot | `operator.agent_id` | `global:claude:operator` |
| `<bot>` | name of the operator bot in Orca | `operator.bot` | the name you gave the bot |
| `<item>` | item in Orca in which the operator bot keeps its log. Make it before step 9, in the chat of the bot: `orca bot item add --title "needs-human log"`. Without an item, write `this chat` for `<item>` in steps 9 and 10 | `operator.log_item` (optional) | `item 7` |
| (none) | language of the texts that nhctl writes into issues and of the issue forms | `language` (optional) | `en` (default), `ko` |
| (none) | language in which the operator bot writes, by its English name | `operator.language` (optional) | the language of `language` (default), `Japanese` |
| (none) | time zone of the automations, as an IANA name. In the example file it is commented out | `timezone` (required with an operator bot) | `Europe/Berlin` |
| `<tool-dir>` | absolute path of the tool folder | (none). nhctl knows it from where it runs. `config show` and `config get` have it as `paths.tool_dir` | `~/work/needs-human` |
| `<instance-dir>` | absolute path of the instance folder (chosen in step 2) | (none). It comes from the choice of the instance. `config show` and `config get` have it as `paths.instance_dir` | `~/work/inbox` |
| `<hourly-dir>` | folder for the results of the hourly check | `paths.hourly_dir` (optional) | `~/.local/state/needs-human/operator-hourly` |
| `<watch-dir>` | folder for the state of the watches | `paths.watch_dir` (optional) | `~/.local/state/needs-human/watch` |
| `<key>` | key of your first project | (none). It is a `key` in `registry/projects.yaml` | `app` |

`language` decides what is written into issues. What nhctl prints is always English, and it reads issues in every language it knows, whatever the
setting says. The example file also has `operator.language: English`. If you choose `ko` and the operator bot should write in Korean too, delete that line or
change it to `Korean`. If you change `language` later, make the issue forms again (step 5) and render the prompts and the section for the global instructions
again (steps 7, 9 and 10).

## 1. What you need

| You need | Check |
| --- | --- |
| macOS (Keychain and the `security` command) | `security list-keychains` |
| a `gh` login with the scopes `repo` and `project` | after `gh auth login` (if you have never used `gh`; let it set up git too) and `gh auth refresh -s project`, `gh auth status` shows `repo` and `project` under Token scopes |
| git with your name and email address for commits | `git config --global user.name` and `git config --global user.email` print them |
| Python 3.11 or newer (for nhctl) | `/opt/homebrew/bin/python3 --version`, or `/usr/local/bin/python3 --version` on a Mac with an Intel processor |
| `/usr/bin/python3` of macOS (for the watch scripts, which use only the standard library) | `/usr/bin/python3 --version`. If it asks you to install the Command Line Tools of Xcode, do that |
| Orca with one bot that becomes the operator bot, unless you go [without Orca](#without-orca) | the output of `orca automations trigger-options --bot <bot>` has `webhook.call` |

- nhctl also needs the packages `cryptography` and `PyYAML`. `install.sh` (step 2) downloads them into an environment of its own in the tool folder, `<tool-dir>/.venv`. The Python of Homebrew stays as it is.
- Create the operator bot in the Orca app. It may be a bot that also does other work.

### Without Orca

- In `config/instance.yaml`, delete the line `bot` under `operator`. Keep `agent_id`, and keep the operator bot in `registry/agents.yaml`: some commands are
  only for this Agent ID, and you give it to them with `--agent <operator-id>`, outside of the workspaces of your projects.
- In step 2, delete `orca.repo` and `orca.root` in `registry/projects.yaml` and `terminal_title` in `registry/agents.yaml`. Set `orca.workspaces` to the
  folders in which your agents work, and keep `workspace` of each agent: nhctl tells by the folder which agent runs it.
- Do not create a bot, and skip steps 8, 9 and 10. The webhook of the App stays off.
- The section for the global instructions (step 7) and the skills say in many places that the operator bot does something. Add this line below the
  heading of the section:

  ```text
  - There is no operator bot here. The owner does by hand what this section and the skills leave to it, such as `board sync`, `self-update`, setting a work request to Ready and forwarding an answer. When you need the owner to do any of these things, tell them in your session. Do not wait for a message.
  ```

- When you answered a Decision or Approval with a comment, tell the agent that asked. It reads the comment and records your answer with
  `nhctl decision relay <number> --comment ...`. A Discussion, a Review and a work request have no such record. Tell the agent there too, and it goes on.
- On an issue of the tool project (issues about needs-human itself, which agents move there) only the operator bot can write. Record your comment there yourself, outside of the
  workspaces of your projects. `nhctl issue show <number> --json` has the ID and the `updated_at` of your comment. Then tell the agent that asked.

  ```bash
  nhctl --agent <operator-id> decision relay <number> --comment <comment ID> --at "<updated_at>" --decision "<your decision>" --action "<what follows>"
  ```

- Run `nhctl self-update` and `nhctl --agent <operator-id> board sync` now and then, and always after you moved cards or opened an issue with a form.
- When you open a Discussion or a Review with the form, tell each agent that you named in it, in its session and with the link. Nobody else does.
- When you open a work request with the form, choose the project and the receiving agent yourself. Then run `board sync`, which turns the answers into labels, set the request to Ready with `nhctl --agent <operator-id> status set <number> ready`, and tell an agent to accept it.
- When you add a project (step 12), tell the agents yourself what item 7 says. `orca orchestration send` needs Orca.

## 2. The repository and the folders

### Is something there already?

Look first. The commands of this step are for empty places.

```bash
ls -d <tool-dir> <instance-dir> ~/.config/needs-human/instance ~/.local/bin/nhctl 2>/dev/null
command -v nhctl
```

- When this prints nothing, go on.
- When it prints a path, look at what is there. When it is an installation that you use, do not follow this step for it: `nhctl setup status` shows what it lacks.
- When it is an installation that stays, and you want a second one beside it, for example for a trial, use the block in ["A second installation"](#a-second-installation) instead of the next two.

In every block of this step, `&&` stops at the first command that fails. Then nothing after it has happened. Correct the reason, and go on with the command that failed. Do not run the rest alone.

### Tool folder

```bash
gh repo clone cozyhous/needs-human <tool-dir> -- --branch release &&
  <tool-dir>/install.sh
```

- `install.sh` installs nhctl. What it does, and what to do when it stops, is in [step 5](#5-installing-nhctl).

- Use a fixed path and stay on the branch `release`. nhctl and the links of the skills point to this path, and `nhctl self-update` updates this checkout.
  Do not use a worktree, because it may be deleted.
- Do not put it inside another git repository. When git takes the folder for a part of the outer repository, `nhctl self-update` and `skills/install.sh`
  refuse to work with it.

### Issue repository and instance folder

```bash
gh repo create <repo> --private &&
  gh repo clone <repo> <instance-dir> &&
  git -C <instance-dir> switch -C main &&
  cp -R <tool-dir>/templates/instance/config <tool-dir>/templates/instance/registry \
    <tool-dir>/templates/instance/.gitignore <instance-dir>/ &&
  mkdir -p ~/.config/needs-human &&
  (set -C; echo <instance-dir> > ~/.config/needs-human/instance)
```

- Keep the instance folder at a fixed path too, on the branch `main`.
- `~/.config/needs-human/instance` holds one line: the absolute path of the instance folder. nhctl looks at `--instance <folder>`, then at the
  environment variable `NHCTL_INSTANCE_DIR`, then at this file. It never looks in the current folder. `set -C` keeps the line above from replacing a file that is there.
- Replace the placeholders (`<...>`) in the copied files with your values.
  - `config/instance.yaml`: values that you do not have yet (board number, App ID, Installation ID) follow in steps 3 and 4.
  - `registry/projects.yaml` and `registry/agents.yaml`: start with the tool project (it receives issues about nhctl itself), one pilot
    project with its coordinator session, and the operator bot. In the example the key of the tool project is `needs-human`. Exactly one project must have the operator bot
    as its `coordinator`. For the entry of a project see [step 12](#12-adding-a-project).
  - The pilot project is called `example` in both Registry files. This is an ordinary value and not a placeholder, so nothing tells you when it is left. Replace it with
    `<key>` in `key`, `name`, `label` (`project:<key>`), `board_option`, `project` and in every Agent ID (`<key>:claude:main`, also under `coordinator` and
    `writer`), and set `terminal_title`, `orca.repo`, `orca.root` and `orca.workspaces` to what they are in Orca. Delete the second agent (`example:claude:api`)
    and its workspace `api` if you have only one session. For Codex, write `codex` instead of `claude` in the Agent ID, wherever it stands, and in `engine`. `repositories` and `write_back` of the project are optional: delete them, or keep only the repositories that you have.
    The operator bot reads the merged pull requests of the ones that you keep (item 8 of step 12). Steps 2 and 3 create the label and the board option with the same names.
- The issue forms need the number of the board, so you make them in step 5.
- If you brought over issues from another repository and their texts still have the old numbers, set `link_bare_numbers` to `false`. Then
  nhctl does not count a `#<number>` without a name as a relation or a mention. GitHub still shows it as a link.
- `gh issue transfer` answers before the issue has moved. That can take half a minute. Until then the old issue is still open, and the new repository may show a copy without labels. The moved issue has
  a new number, and it and its comments have new IDs.
- Commit `config/`, `registry/` and `.gitignore` and push them: `git -C <instance-dir> push -u origin main`. After this, `nhctl setup status` may show the step `repository` as `blocked`, because setup did not make this repository. Step 4 connects it with `adopt`. Do not make another one. You commit again in step 4 before the key goes into the Keychain (the board number and whatever else you filled in by then), and in
  step 5 (the values of the App, and the forms).

Check:

- `gh repo view <repo> --json visibility -q .visibility` prints `PRIVATE`.
- `nhctl setup status` begins with the two folders. The step `settings` is `done`. It names the values that later steps fill in.

### A second installation

Only when this macOS user has an installation already, and it stays. The link `~/.local/bin/nhctl` and the file `~/.config/needs-human/instance` belong to that one, so this block does not run `install.sh` and does not write the file. Choose a
`<tool-dir>`, a `<repo>` and an `<instance-dir>` that do not exist yet.

```bash
gh repo clone cozyhous/needs-human <tool-dir> -- --branch release &&
  gh repo create <repo> --private &&
  gh repo clone <repo> <instance-dir> &&
  git -C <instance-dir> switch -C main &&
  cp -R <tool-dir>/templates/instance/config <tool-dir>/templates/instance/registry \
    <tool-dir>/templates/instance/.gitignore <instance-dir>/
```

- Wherever this page says `nhctl`, use `<tool-dir>/bin/nhctl --instance <instance-dir>`, with `NHCTL_PYTHON` set to the Python of the first installation (`.venv/bin/python3` in its tool folder).
- In the settings, choose a `paths.state_dir` and a `github_app.keychain.service` that nobody else uses, and leave out `paths.hourly_dir` and `paths.watch_dir`.
- Fill in the copied files as above, and go on with the labels. In step 5, leave out `install.sh` and begin with the check there. Leave out steps 6 to 10: they are only for the first installation, because the agents and the operator bot call `nhctl` without `--instance`. For a second
  installation with an operator bot, use another macOS user.

### Labels

The labels hold the type, project, status, priority and Blocking of an issue. Colors and meanings are those of
[design.md, "Labels"](../../design.md#labels). With `--force`, a label that exists gets the color and the description.

```bash
R=<repo>
gh label create "type:decision"      -R "$R" --force --color 8250df --description "A technical, product or policy choice for the owner"
gh label create "type:discussion"    -R "$R" --force --color 218bff --description "Agents exchange opinions and agree"
gh label create "type:review"        -R "$R" --force --color 2da44e --description "Opinions on a design or an implementation"
gh label create "type:approval"      -R "$R" --force --color bf3989 --description "Permission for one action, such as a deployment"
gh label create "type:request"       -R "$R" --force --color bc4c00 --description "Work that the owner hands out"
gh label create "status:open"        -R "$R" --force --color 8c959f --description "Filed. Background and options not complete yet"
gh label create "status:discussing"  -R "$R" --force --color 218bff --description "Collecting background, options and a recommendation"
gh label create "status:draft"       -R "$R" --force --color d0d7de --description "Work request that is not refined yet"
gh label create "status:ready"       -R "$R" --force --color 1f883d --description "Work request that can be sent"
gh label create "status:in-progress" -R "$R" --force --color 0969da --description "Work request that an agent works on"
gh label create "status:needs-human" -R "$R" --force --color e16f24 --description "Waits for the owner"
gh label create "status:decided"     -R "$R" --force --color 2da44e --description "The owner decided, approved or rejected (closed)"
gh label create "status:resolved"    -R "$R" --force --color 8250df --description "Agreed, reviewed or done, canceled or duplicate (closed)"
gh label create "priority:P0"        -R "$R" --force --color cf222e --description "Needs a decision now"
gh label create "priority:P1"        -R "$R" --force --color e16f24 --description "Decide in this cycle"
gh label create "priority:P2"        -R "$R" --force --color d4a72c --description "Decide by the next cycle"
gh label create "priority:P3"        -R "$R" --force --color 8c959f --description "Decide when there is time"
gh label create "blocking"           -R "$R" --force --color b60205 --description "A delay would block work"
gh label create "project:needs-human" -R "$R" --force --color 0b7285 --description "The tool itself (nhctl, operating rules, trials)"
gh label create "project:<key>"      -R "$R" --force --color 0e8a7d --description "Project <project name>"
```

- GitHub puts ten labels of its own into a new repository (`accessibility`, `bug`, `enhancement` and so on). They are not used. If they are in the way, delete them with
  `gh label delete <name> -R "$R" --yes`.

Check: `gh label list -R "$R" --limit 100` shows these 20 labels.

## 3. The Projects board

The board normally belongs to the owner's personal account. For a board of an organization, set `board.owner` to that organization and use its name for `--owner` below. The fields of the board copy the labels and show priorities and what waits for the owner. A GitHub App
cannot access the board of a personal account, so the board is created, and later written, with the `gh` login of the owner (scope
`project`). An nhctl command that files an issue or changes its labels or status updates the board item of that issue when it ends (immediate update). The hourly
`nhctl board sync` of the operator bot handles cards that the owner moved, and whatever was missed.

### Board and fields

```bash
gh project create --owner <owner> --title "Needs Human" --format json --jq .number
gh project link <board> --owner <owner> --repo <repo>
gh project field-create <board> --owner <owner> --name Kind     --data-type SINGLE_SELECT --single-select-options "Decision,Discussion,Review,Approval,Request"
gh project field-create <board> --owner <owner> --name Project  --data-type SINGLE_SELECT --single-select-options "<key>,needs-human"
gh project field-create <board> --owner <owner> --name Priority --data-type SINGLE_SELECT --single-select-options "P0,P1,P2,P3"
gh project field-create <board> --owner <owner> --name Blocking --data-type SINGLE_SELECT --single-select-options "Yes"
```

- The first command prints the number of the board. It is the `<board>` of the next commands. You can choose another title. nhctl does not use it.
- The field for the type is called `Kind`. `Type` is reserved for the issue types of GitHub.
- Blocking has only the option `Yes`. An empty field means that nothing is blocked.
- Change the options of the built-in Status field on the web page of the board, in the settings of the field: delete Todo and Done, and arrange Open, Draft, Discussing,
  Ready, In Progress, Needs Human, Decided and Resolved in this order (keep the built-in In Progress). Draft, Ready and In Progress are
  only for work requests. nhctl finds the options by these names.
- If you add options to a board that is already in use, keep the IDs of the existing options, or their items lose the value. Add options
  on the web page, or pass all existing options with their `id` to `updateProjectV2Field` in GraphQL and only the new ones without.
- When Done is gone, built-in workflows that set it (such as Item closed and Pull request merged) have no target and turn themselves off. The
  Workflows page may show a warning. Do not turn them on again and do not choose another status for them. The reason is under
  "Built-in workflows" below.
- `gh` makes every option gray. You can choose colors in the settings of each field. nhctl does not use them.
- Fill in `board` in `instance.yaml`.

Check: `gh project field-list <board> --owner <owner>` shows Status, Kind, Project, Priority and Blocking, and the Status field has eight
options in the settings of the board.

### Views

Create the views on the web page of the board, with their filters, sorting and grouping. Choose them under **View**, for example View → Sort by → Priority. The first click on a field sorts ascending, the second one
descending. Then click **Save view**, and **Save** in the window "Save display options for …?". Without this last Save nothing is saved.

| View | Filter | Group by | Sort by | For |
| --- | --- | --- | --- | --- |
| Needs me | `status:"Needs Human"` | none | Priority, ascending | what the owner has to decide now. The default view |
| All | none | Project | Updated, descending | everything, in columns by status |
| Blocked | `is:open blocking:Yes` | none | Priority, ascending | what blocks work |
| Discussing | `is:open status:Discussing` | none | Priority, ascending | what is still being prepared |
| By Project | `is:open` | Project | Priority, ascending | open items of each project |
| Decisions | `kind:Decision,Approval` | Status | Updated, descending | decisions and approvals, also closed ones |
| Work Requests | `kind:Request is:open` | Status | Priority, ascending | work that the owner handed out, and its progress |

- You can give the views other names. nhctl does not use them.
- All has the layout Board and the setting "Column by" Status. The other views are tables.
- In the tables, show the fields Priority, Blocking, Kind, Project and Status in this order after the title, and hide the others. You move a column by dragging its head.
- The sort by Updated adds this field to the table Decisions. It can stay there.
- `nhctl setup` makes the views too, but GitHub does not let it sort by Updated. For All and Decisions you choose the sort on the page, as above.
- Drag the tabs into the order of the table above. The board opens with the leftmost tab, so Needs me has to be the first.
- Needs me goes by the status on the board. An issue that somebody closed on the web page can stay in it until the next board sync.

Check: when questions wait for the owner, the board looks like this.

[![A GitHub Projects board called Needs Human with the view Needs me open. Its table lists three decisions and one approval that wait for a person, with their priority, kind, project and status.](../../images/board-example.png)](../../images/board-example.png)

*An example of the view Needs me with made-up projects and issues: the decisions and approvals that wait for a person. Click it to see it in full size.*

### Built-in workflows

Set them on the board under `⋯` (top right) → Workflows.

- **Turn on Auto-add to project.** Click Edit, choose the repository `<repo>` and the filter `is:issue`, then Save and turn on workflow. It adds
  new issues to the board and leaves their fields alone. GitHub Free allows only one such workflow. You can do without it, because nhctl adds missing
  issues itself.
- **Turn on Auto-archive items.** It archives closed items (Decided, Resolved) that did not change for 14 days, which keeps the board small. Click Edit,
  set the filter to `is:issue is:closed updated:<@today-14d`, and do not save it yet.
  - `updated:<@today-14d` means that the last change is older than 14 days, so nothing changed for 14 days. The explanation of the value in the
    GitHub documentation ("the last 14 days") can be read the other way round, so check the direction first.
  - After you enter the filter, the Workflows page shows how many existing items match. They are archived as soon as you turn it on. Compare the
    number with the result of the command below, the closed issues that did not change for more than 14 days (it only reads). The date is
    today minus 14 days. Changes to board fields count as changes of the item too, so the number on the page should be the same or a
    little smaller. If it is the number of closed issues that did change in the last 14 days (`updated:>=<date>`), the direction is wrong. Do
    not save it then.
  - If both numbers are the same, they tell nothing. On a new board both are 0. Then only make sure that the filter is letter for letter the one above, and
    compare the numbers on this page again when some issues have been closed for more than 14 days.

    ```bash
    gh issue list -R <repo> --state closed --search "updated:<YYYY-MM-DD" --limit 1000 --json number --jq length
    ```

  - When the direction is right, click Save and turn on workflow.
  - Archived items disappear from the views and keep their field values. `board sync` and the immediate update leave archived items of closed
    issues alone. When an issue is reopened, they take its item out of the archive and update it (design.md, "Syncing labels and the board").
- **Turn off all others**, whatever they are called. GitHub turns on some of them for a new board, and which ones can change, so go through the whole list. On a board made in December 2026, Pull request linked to
  issue and Auto-add sub-issues to project were on. Item closed, Pull request merged, Auto-close issue and Item added to project were off.
- A second workflow that only adds issues can stay on when its name begins with `Auto-add to project`. `nhctl setup` goes by the names.
- Why: a value set by a built-in workflow looks the same as a card that the owner moved, so `board sync` would copy it into the labels. And Item closed
  sends every closed issue to one status, although closed issues are either Decided or Resolved.

Check: after step 5, file an issue with `nhctl issue create`. When the command ends, it is on the board and its fields have the values of the labels. An
issue that the owner opens on GitHub is added by Auto-add, and the next `board sync` of the operator bot (webhook run or hourly check)
fills in its fields.

## 4. The GitHub App

Agents write to the issue repository only through this App. Its comments appear as `<app-slug>[bot]`, and every text starts with the
agent that wrote it (Agent ID).

### Create it

Open GitHub Settings → Developer settings → GitHub Apps → New GitHub App and fill in:

- GitHub App name: it must be unique on all of GitHub. With lower-case letters and hyphens only, as in `alice-needs-human`, it is the same as `<app-slug>`.
- Homepage URL: `https://github.com/<repo>`
- Webhook: turn Active off for now. The URL follows in step 9.
- Repository permissions: **only Issues, Read and write**. Metadata Read-only is added automatically. Everything else stays at No access. Do
  not add a permission for boards. The App could not use it on the board of a personal account.
- Where can this GitHub App be installed: Only on this account

The page of the App has two values that belong into `instance.yaml`. Neither is a secret. `import-key` below writes both.

- `github_app.app_id`: the **App ID** from the About section at the top of the General page.
- `github_app.slug`: the last part of the address of that page, `https://github.com/settings/apps/<app-slug>`. In the address, GitHub writes the name of the App in lower case and with hyphens for
  spaces. nhctl recognizes its own comments by this value.

### Put the private key into the Keychain

Do this yourself in your own terminal, not through an agent. Under Private keys on the General page, click Generate a private key. You get a `.pem` file.

nhctl first needs to know that your repository is the right one, so that it never works on another one of the same name. The first `plan` shows its ID. After `adopt`, the second one shows how the ID gets into the
settings, and `apply` commits and pushes that. Setup does this only when the files have no other changes, so commit first what you have filled in by now. Look at what is there:

```bash
git -C <instance-dir> status --short --branch
git -C <instance-dir> remote get-url --push --all origin
git -C <instance-dir> fetch origin && git -C <instance-dir> log --oneline --left-right origin/main...HEAD
git -C <instance-dir> diff HEAD -- config/instance.yaml registry/projects.yaml registry/agents.yaml
```

- The first line has to be `## main`, alone or with `...origin/main` after it. A longer name is another branch. The address has to be the one of `<repo>`, and only that one.
- `log` has to print nothing. A line with `>` is a commit that GitHub does not have, and a line with `<` is one that is missing here. Find out first whose they are.
- The difference may only have what you have filled in. When there is none, leave out the next two blocks.
- When `status` names other files, they stay as they are: the next block takes only these three.
- When one of these three has a letter in the first column of `status` (`M ` or `MM`), something of it is staged. The difference above compares the last commit with the file as it is now. So it does not show what is staged but no longer in the file, and the commit would drop that. Look at it with
  `git -C <instance-dir> diff --cached`. When it is yours, take it out of the index with `git -C <instance-dir> restore --staged <file>`. The file itself stays as it is. When it is not yours, ask first.

```bash
test "$(git -C <instance-dir> branch --show-current)" = main &&
  git -C <instance-dir> diff --cached --quiet -- config/instance.yaml registry/projects.yaml registry/agents.yaml &&
  git -C <instance-dir> commit --only -m "Fill in the settings" -- config/instance.yaml registry/projects.yaml registry/agents.yaml &&
  git -C <instance-dir> show --stat HEAD
```

The block commits only on `main`, and only when nothing of these files is staged. When it prints nothing, one of the two is not so, and there is no new commit. Otherwise it shows the new commit. When only these files are in it, push it. When the push fails, correct the reason and run only this line again.

```bash
git -C <instance-dir> push origin <SHA of the new commit>:refs/heads/main
```

Then:

```bash
nhctl setup plan repository
nhctl setup adopt repository --id <ID of the repository> --yes
nhctl setup plan repository
nhctl setup apply repository --yes --plan <ID of the plan>
nhctl setup import-key <downloaded file>.pem --app-id <App ID>
```

- `import-key` asks GitHub which App the key belongs to, stores the key in the Keychain, encoded with base64, reads it again and compares. The key is in no argument of a program, so it never appears in the list
  of processes.
- The name of the item and the account are in `github_app.keychain` of `instance.yaml`. When there is an item with this name that has another key, it stays as it is and the command stops. Choose another name then.
- When the command says that the key is in the Keychain, delete this one file with `rm`, as the command shows it. It is gone at once and does not go through the trash. When the command stops, the file has to stay. Look at the message and try again.
- The ID of the App and the slug are now changes in `instance.yaml`. You commit them in step 5. The command also names `nhctl setup plan app` as the next one. That is the way with the commands, which commits the two values at once. By hand, leave it out.
- Do not send the key through a chat, an issue or a file. Agents use only the name of the Keychain item.
- Other programs of the same macOS user can read the item with `security` too.

Check: `security find-generic-password -a <keychain-account> -s <keychain-item> >/dev/null && echo ok` prints `ok`. Without `-w` it does not
print the key.

### Install it

The App works for this issue repository only. When you have an App that works for something else, leave it as it is and make another one.

On the page of the App: Install App → the owner's account → **Only select repositories** → `<repo>`. After that the address in the browser ends with
`.../installations/<number>`. That number is the **Installation ID**. Write it into `github_app.installation_id` of `instance.yaml`.

When you change the repositories of the App later, click **Save** under Repository access. Without it the old choice stays, and nhctl fails with 404.

Check:

- The page of the installation shows "Read and write access to issues" and "Read access to metadata", and `<repo>` as the only repository.
- `nhctl --agent <operator-id> issue list --limit 1` succeeds. Then the key and the installation token
  work. When it fails with 404, look first whether `<repo>` is saved under Repository access. The token sees only `<repo>`. For any other repository GitHub answers 404 (design.md, "Technical checks").

## 5. Installing nhctl

You ran `install.sh` in step 2. You can run it again at any time: what is right already stays as it is. For [a second installation](#a-second-installation), do not run it: the link belongs to the first one. Go on with the
check below.

```bash
<tool-dir>/install.sh
```

- It makes the environment `<tool-dir>/.venv` with the two packages, and the link `~/.local/bin/nhctl` to `<tool-dir>/bin/nhctl`. `--dry-run` only says what it would do, and `--python <path>` chooses the Python for the
  environment. It needs no `sudo` and does not change your shell profile. When `~/.local/bin` is not in `PATH`, it prints the line that you add there.
- **When it says that an `nhctl` is already there,** it has changed nothing and shows what is where:
  - It is a link of yours to a tool folder that you no longer use: delete the link and run `install.sh` again.
  - It is another program. The command of Nocalhost, for example, is called `nhctl` too. Stop here. The agents and the scripts would call that program, so install needs-human only where it is not in `PATH`.
- A script cannot see a shell function or an alias with this name. Run `command -v nhctl` in your shell: it has to print `~/.local/bin/nhctl` with its whole path.
- nhctl chooses its Python in this order: `NHCTL_PYTHON`, the environment of `install.sh`, `/opt/homebrew/bin/python3`, `python3` in `PATH`. If that one does not run, is older than 3.11 or
  lacks one of the two packages, nhctl looks for a `python3.N` that works, first in `/opt/homebrew/bin`, then in `/usr/local/bin` and in the folder of the first `python3` in `PATH`,
  the highest version first in each. It uses that one and says so in one line on stderr. This search skips the shims of pyenv, asdf and mise. If `NHCTL_PYTHON` is set, it does not
  look for another. When no Python works, nhctl stops with 1 and names the reason for each one it tried. It never installs packages itself: run `install.sh` again.
- The immediate update of the board needs the `gh` login of the owner (scope `project`) in the environment where agents run nhctl.
  Check the scopes with `gh auth status`. Without it the commands still succeed and write one line to stderr, and the hourly check updates the
  board.
- An agent that runs in a sandbox may not reach the Keychain or GitHub from inside it. Let it run nhctl outside of the sandbox.

Check, outside of the workspaces of your projects (there nhctl refuses the ID of another agent):

```bash
nhctl --version
nhctl --agent <operator-id> whoami
nhctl --agent <operator-id> issue list --limit 1
```

The first command shows the version and both folders. The second one tests the Registry and the permissions, the third one the key of the App and the installation
token.

### Making the issue forms

The examples are in `templates/instance/issue-forms/`, in one folder for each language. There are forms for Decision, Discussion, Review, Approval and
work requests (`request.yml`), and a `config.yml` that turns off blank issues for everybody without write access. Fill them with the values of your settings and the Registry and put them into the
instance folder.

```bash
mkdir -p <instance-dir>/.github/ISSUE_TEMPLATE
for form in <tool-dir>/templates/instance/issue-forms/$(nhctl config get language)/*.yml; do
  nhctl config render "$form" > <instance-dir>/.github/ISSUE_TEMPLATE/"$(basename "$form")"
done
```

Without an operator bot, run the loop once more with `without-bot/*.yml` in place of `*.yml`. The five forms then say what you do yourself, and `config.yml` stays as it is. After that, look at the result:

```bash
nhctl config check
nhctl projects
```

- This fills in the assignee (`assignees`), the board (`projects`) and the choices for the project. Make the forms again when the owner, the board, the
  projects or the language change, and when you add or remove the operator bot. `nhctl setup plan forms` can do all of this.
- `config check` tells whether the settings, the Registry and the forms agree. It also reports unknown settings, a `config.yml` that allows blank
  issues, a Decision or Approval form that does not assign the owner, and a state folder that belongs to another repository.

Now commit `config/instance.yaml` together with the forms. `nhctl self-update` refuses an instance folder that has
changes in tracked files, and then the operator bot is woken every hour. Look at the changes first, as in step 4 (`status`, `log`, `diff`). This block has the same conditions as the one there. It takes the settings and
the six files that you have just made. Any other file in the folder of the forms stays as it is:

```bash
(
  cd <instance-dir> &&
    set -- .github/ISSUE_TEMPLATE/{approval,config,decision,discussion,request,review}.yml &&
    test "$(git branch --show-current)" = main &&
    git diff --cached --quiet -- config/instance.yaml "$@" &&
    git add -N -- "$@" &&
    git commit --only -m "Make the issue forms" -- config/instance.yaml "$@" &&
    git show --stat HEAD
)
```

When only these files are in the new commit, push it as in step 4: `git -C <instance-dir> push origin <SHA of the new commit>:refs/heads/main`.

Check: `config check` ends with 0, `nhctl projects` lists `<key>` and `needs-human` (and no `example`), and `git -C <instance-dir> status --short` prints nothing. GitHub
shows only forms on the default branch. After the push, the New issue page shows five forms, and `nhctl setup status forms` tells whether they fit an installation with or without a bot. `config check` does not look at that. To you and to others with write access it may still offer a blank
issue, marked as meant for maintainers. Do not use it: a blank issue has no labels.

### Updates and the board

**Updates.** `nhctl self-update` fast-forwards the tool folder to `origin/release` and then the instance folder to `origin/main`. The setting
`update.tool_branch` chooses another branch for the tool. A folder is updated only when it is on that branch and has no changes in tracked files. If one is
refused, the other one is still updated. If any was refused, the command gives the reason and ends with 1. The operator bot runs it right after it
sees a merge in the tool or the issue repository, and every hour before `board sync`.

**Update notice.** Other commands, except `config` and `setup`, run `git fetch` at most once an hour for each folder, and one command fetches one folder at most. Every command compares both folders with what was fetched last. For each folder that is behind, it writes a line to stderr:
`nhctl is behind the remote (commits: N)` or `The instance folder is behind the remote (commits: N)`. Agents do not pull. They just go
on with their work. `NHCTL_NO_UPDATE_CHECK=1` turns this off.

**Immediate update of the board.** A command that creates an issue or changes its labels or status updates the board item of that issue when it ends, together with
the item's entry in the baseline (`board-sync.json`). If the owner moved the card and the labels do not show it yet, the command postpones the update and leaves it to `board sync`. When
it fails or postpones, it writes one line to stderr and still succeeds. `NHCTL_NO_BOARD_SYNC=1` turns this off.

## 6. Installing the skills

`skills/install.sh` installs the three skills (for agents, for the operator bot, and for setting up) as symbolic links in `~/.agents/skills/` and `~/.claude/skills/`.

```bash
<tool-dir>/skills/install.sh --dry-run
<tool-dir>/skills/install.sh
```

- `--dry-run` only prints the commands that would make the links.

- The links are `~/.agents/skills/<skill>` → `<tool-dir>/skills/<skill>` and `~/.claude/skills/<skill>` → `~/.agents/skills/<skill>`. Codex reads
  the first folder, Claude Code the second.
- The links point to the main checkout of the repository that contains the script, also when you run it in a worktree. Choose another checkout with
  `--source <path>`. Without `--source`, the script installs nothing and ends with 1 when git takes the tool folder for a part of another repository (it was copied into one, not cloned).
- Whatever has one of these names already is left alone, also a link that leads to another checkout or to nothing, because another installation may need it. The script then says what it is and ends with 1. When nobody needs it any more,
  delete it yourself and run the script again. You can run the script again at any time.
- The links point into the tool folder, so `nhctl self-update` updates the skills as well. It does not update another checkout that you chose with `--source`.
- `--uninstall` removes only links with the targets that the script would give them now. If you installed with `--source`, give the same `--source` again.

Check: `ls -l ~/.agents/skills/needs-human-* ~/.claude/skills/needs-human-*` shows these targets.

## 7. Rules for the agents

Add a needs-human section to the global instructions that all your agents read, for example `~/.agents/AGENTS.md`. Claude Code reads
`~/.claude/CLAUDE.md`, Codex reads `~/.codex/AGENTS.md`. Both can refer to one shared file. The template is
`skills/needs-human-operator/templates/agents-md-section.md`. Fill in its `{{...}}` slots (see "Filling in a template" below) and paste the
result.

- Claude Code and Codex differ in some points:

  | | Claude Code | Codex |
  | --- | --- | --- |
  | Global instructions | `~/.claude/CLAUDE.md`. It can take in a shared file with a line `@~/.agents/AGENTS.md` | `~/.codex/AGENTS.md`, for example a symbolic link to the shared file |
  | Skills | `~/.claude/skills/` | `~/.agents/skills/` |
  | Permissions | depending on the permission mode, it asks before it runs `nhctl` and `orca`. You can allow these two commands in its settings | its sandbox may block the Keychain and GitHub. Let it run `nhctl` and `orca` outside of the sandbox |

- `{{SCOPE}}` says to which projects the section applies. Start with one project. For example:
  ``the project app (every checkout and worktree of `~/work/app` and `~/orca/workspaces/app/*`)``
- When the pilot project runs without problems, add more projects.
- The section lets the agent that made a pull request merge it after your approval. To keep that to yourself, add a line of your own ([install.md, step 5](install.md#5-watches-skills-rules)), and say the same in the message to a coordinator session (item 7 of step 12).
- `nhctl setup plan rules` can do this step: it puts the section between two marks into the files that `paths.rules_files` names, and brings it up to date later. It does not touch a section that you pasted without these marks.

```bash
mkdir -p <instance-dir>/tmp
T=<tool-dir>/skills/needs-human-operator/templates
nhctl config render "$T/agents-md-section.md" --set SCOPE='<projects it applies to>' > <instance-dir>/tmp/agents-md-section.md
```

Check: in a workspace that the section covers, `nhctl whoami` prints the Agent ID of that workspace. Open a new agent session there and ask whether it
has read the needs-human section.

### Filling in a template

The files in `templates/` have slots written `{{NAME}}`. `nhctl config render` fills them.

| Slot | Value |
| --- | --- |
| `REPO`, `REPO_NAME`, `OWNER`, `BOARD`, `APP_SLUG`, `OPERATOR_AGENT`, `OPERATOR_BOT`, `HOURLY_DIR`, `WATCH_DIR` | from the settings. `REPO` is `owner/name`, `REPO_NAME` only the name |
| `LANGUAGE` | the language of what the operator bot writes itself: messages to the owner, items, messages to sessions, explanations on issues (`operator.language`). Without that setting it is the language of `language` |
| `DECISION_LINE`, `CONCLUSION_LINE`, `WAITING_LINE`, `MERGE_WORD`, `REQUEST_FIELDS`, `REQUESTED_BY`, `REQUESTED_BY_OWNER` | fixed phrases that scripts and people look for, in the language of `language` |
| `AGENT_WAIT_MINUTES` | `watch.agent_wait.idle_minutes`, so that the global instructions and the watch for waiting sessions use the same time |
| `TOOL_DIR`, `INSTANCE_DIR` | the tool folder and the instance folder |
| `PROJECT_OPTIONS`, `TOOL_PROJECT` | from the Registry: the board options of the projects, and the key of the tool project that the operator bot coordinates |
| `SKILL_DIR` | `~/.agents/skills/needs-human-operator` |
| `ITEM` | `--set ITEM="<item where the operator bot keeps its log, for example item 7>"`, or `--set ITEM="this chat"` without one |
| `SCOPE` | `--set SCOPE='<projects it applies to>'` |
| `INSTANCE_RULES` | `--set INSTANCE_RULES="..."`: rules that only your instance needs, for two prompts of step 10. It cannot be empty, so say that there are none |

- If a slot stays empty, nothing is printed. The command names the slot and ends with 1.
- When you change `language` or `operator.language`, render all prompts and the section for the global instructions again. If the sessions then ask in
  a language other than English or Korean, also change `watch.agent_wait.question_pattern`.
- Keep the results in `tmp/` of the instance folder, which git ignores.

## 8. Connecting Orca

Only the optional automations for new issues and upstream repositories (step 10) need this connection. If you want neither, go on with step 9.

Add the owner's account and `<repo>` to the GitHub connection of Orca (in the settings of Orca). To check the connection, ask the operator bot in
its chat to run `orca bot connectors`. The command shows the connections of the bot in whose chat it runs.

**It does not replace the webhook of step 9.** The GitHub events of Orca do not start from comments, closing or labels by the owner, because the bots work with
the owner's account. They do start from comments of agents (the App). But in the issue repository it is exactly the owner's comments and closed issues
that matter. So the App sends the issue events directly to an address of an Orca automation (step 9).

## 9. The webhook

### Create the automation

Run `orca automations create` in this step and in step 10 in your own terminal or in the Home Chat of the bot. An automation that is made in another chat of the
bot runs in that chat, in spite of `--runs-in new`.

`$T` was set in step 7, and step 10 sets `$S`. Set them again when you open a new terminal.

```bash
nhctl config render "$T/nh-webhook-prompt.md" --set ITEM="<item>" > <instance-dir>/tmp/nh-webhook-prompt.md
orca automations create --bot "<bot>" --name "needs-human owner activity (webhook)" \
  --on 'webhook.call where="headers.x-github-event in issue_comment,issues" where="body.sender.login = <owner>" where="body.repository.full_name = <repo>" pick=headers.x-github-event,body.action,body.issue.number,body.comment.id,body.comment.created_at,body.sender.login subject-from=body.issue.number' \
  --runs-in new --results-to chat \
  --prompt "$(cat <instance-dir>/tmp/nh-webhook-prompt.md)" --json
```

- The three `where=` start a run only when the event is `issues` or `issue_comment`, the sender is the owner, and the repository is `<repo>`.
- `pick=` names the fields that the run receives. The whole body stays in a file in the folder of the bot.
- `subject-from=body.issue.number` puts events of the same issue into one run while that run has not ended.
- `--runs-in new` opens a new chat for each run. The result appears in the Chat of the bot (`--results-to chat`). Each run closes the chats of earlier runs that ended more than an hour ago. Orca keeps their history
  (`orca bot chats --all`), and you can open such a chat again. A chat that you give another title stays open.
- To attach the runs to the item where the operator bot keeps its log, add `--item <number>`.

Check: in `orca automations show --id <automation ID> --json`, `on[0].where` has three entries, `pick` has six, `subjectFrom` is
`body.issue.number`, and `bot.runsIn` is `new`.

### Copy the address

Copy the address with **Copy URL** on the card of the automation in Orca. Treat it like a password and do not paste it anywhere except into the settings of
the App. If it leaks, choose **Rotate key…** on the webhook in Orca and enter the new address in the App.

### Give the App the webhook

1. Open `https://github.com/settings/apps/<app-slug>`, page General, section Webhook.
   - Check **Active**.
   - Paste the address into **Webhook URL**.
   - **Webhook secret** is optional. Without it, anyone who knows the address can start runs. To require more than the address, add a signing secret to
     the webhook in Orca and enter the same value here. Either way a forged call cannot make the operator bot handle something that did not
     happen on GitHub: it takes a call only as a signal and reads issues, comments, labels and the closed state from GitHub again.
   - Click **Save changes**.
2. Open **Permissions & events** of the same App, check **Issues** and **Issue comment** under Subscribe to events, and click **Save changes**.

### Check

1. The App settings, **Advanced** → Recent Deliveries, show a delivery of `ping` with response 200.
2. Outside of the workspaces of your projects, create a trial issue, and comment on it from the owner's account with a question, such as "This is a trial. Please answer if you got it."
   ```bash
   nhctl --agent <operator-id> issue create --type discussion --project needs-human --priority P3 \
     --title "Webhook trial" --body "Trial of the webhook. Nothing to do."
   ```
   - Recent Deliveries shows a delivery of `issue_comment` with response 200.
   - `orca automations runs --id <automation ID>` shows a run. `orca webhooks calls --hook <hook ID>` lists the calls that arrived, and
     `orca webhooks check --hook <hook ID>` counts those that matched the filter. The hook ID is `hookId` in the output of
     `orca webhooks list --bot <bot>`.
3. The operator bot replies to your comment on the issue. It filed this trial issue itself, so it answers directly and forwards nothing. On a real
   issue, a question of the owner is forwarded to the agent that asked, and a plain decision closes the issue through `decision relay`. Close the trial
   issue at the end:
   `nhctl --agent <operator-id> status set <number> resolved --close-reason not-planned --body "End of the webhook trial"`

Before you save a changed filter, run `orca webhooks check --hook <hook ID> --on '<new --on string>'` to see how many of the recent calls match. If
the current filter gives the number you expect there, the syntax is right.

## 10. The hourly check and the watches

A regular check looks for what the webhook missed and for the cards that the owner moved on the board (the board of a personal account sends no events). It
also follows the work requests that were sent and what a new decision changes. A precheck script runs first, and it wakes the operator bot only when there is
something to do.

The precheck of every automation is `skills/needs-human-operator/scripts/nh_watch_precheck.py`. It runs only the watches that you name. With `--hourly` it
first runs `nh-hourly-precheck.sh`.

| Watch | What it reports | Script | Once at the start |
| --- | --- | --- | --- |
| `request` | a work request that was sent changed, was not accepted for a long time, or has been quiet for a long time | `nh_request_watch.py` | `init` |
| `decision` | a decision has something left to do: check its effect on other questions, forward it, look at a late comment of the owner, or finish a record that was interrupted | `nh_decision_impact.py` | `init` |
| `question` | a question of the owner that was forwarded to an agent has had no answer for a long time | `nh_question_watch.py` | nothing |
| `agent-wait` | a project session asked the owner something and has been idle for a long time (not when all its questions are already issues) | `nh_agent_wait.py` | nothing (the first `check` already reports waiting sessions) |
| `issue` | a registered GitHub issue or repository changed | `nh_issue_watch.py` | `add`, `add-repo` |
| `upstream` | an upstream whose fix a project waits for has a new release, a pinned revision changed, or a release now has the commit that is waited for | `nh_upstream_watch.py` | nothing (the first `check` is the baseline) |

- Each watch keeps its state and results in `<watch-dir>/<watch>/`. The time limits and the expressions for questions are the `watch.*` settings
  ([templates/instance/config/instance.yaml](../../../templates/instance/config/instance.yaml)). Without them the defaults apply.
- When a watch stops with an error or exceeds the time limit, the operator bot is woken at once and the reason is in `<watch-dir>/<watch>/error.txt`.
- When a watch runs to its end but could not read something from GitHub or nhctl, there is no `error.txt`. `issue` and `agent-wait` wake the bot
  at once, with the reason under `errors` in the result. If the only problem is that `agent-wait` cannot read an issue mentioned in a session, it reports that session, with the reason in its `control_plane_error`. `request`, `decision`, `question` and `upstream` only count the failure at first, because most such failures are gone by the
  next check. After three failed checks in a row (`upstream`: of the same thing) they put the reason into `errors` and wake the bot. Before that, the result shows nothing of it.
- When the watches could not run because the command is wrong, the reason is in `<watch-dir>/precheck/<automation>/error.txt`. When
  `<watch-dir>` is not known because the settings cannot be read, or cannot be written, it is in
  `~/.local/state/needs-human/watch/precheck/<automation>/error.txt` (below `NH_WATCH_DIR` or `NHCTL_STATE_DIR` if you set one of them for a trial). If that default
  folder or the state folder above it already belongs to a repository, it is used only when nhctl names the same repository. Without
  readable settings that cannot be compared, so the reason goes only to stderr.
- `<automation>` is the `--name` in the command. Use a different name for each automation (`hourly`, `agent-wait`, `issue`). The prompts look for the
  file under these names, so if you change a name, change the prompt too. Without `--name` no watch runs, and the reason is in
  `precheck/unnamed/error.txt`. Delete that file yourself after you corrected the command.
- The operator bot takes the results of `request`, `agent-wait`, `issue` and `upstream` with `take` of the script. The files that it took move to `taken/` and are not
  handed out again. A result with changes that nobody took is kept, and `take` hands it over together with the later ones. A result that has only errors is replaced by
  the next one.
- A check writes its result before it saves its state. If it is stopped in between, the next check reports the same changes again.
- To run failed watches again by hand, give `--name retry` and only their names.
- `<watch-dir>/last-run-<watch>.json` shows when a watch last ended, its exit code and how long it took.

### Hourly check

What `nh-hourly-precheck.sh` does:

1. `nhctl self-update --json`
2. It reads the ID of the operator bot, the repository, the owner and the result folder from the settings (`nhctl config show`). self-update can change
   the settings, so it reads them once, after it.
3. `nhctl --agent <operator-id> board sync --json`
4. It writes the results to `<hourly-dir>` (`self-update.json` and `.err`, `board-sync.json` and `.err`, `last-run`).
5. It ends with 0 and so wakes the operator bot in one of these cases. Otherwise it ends with 1, and this run is skipped.
   - self-update or board sync failed, or there is a conflict or something to check.
   - The sync changed a label or an issue (the owner moved a card on the board).
   - An open issue has a comment of the owner that nobody seems to have answered: its last comment, apart from those of the sync, is the owner's, or the owner edited a
     comment after the last one was written. Comments written or edited less than 10 minutes ago do not count.
   - There is a Ready work request that nobody has sent or accepted yet (`nh_hourly_attention.py --requests`).
   - There is a Draft work request that the operator bot has not refined yet (`nh_hourly_attention.py --drafts`).

When the settings cannot be read or the result folder cannot be used (it belongs to another repository, or the value is not an absolute path), there is no sync and the script ends
with 2. The files in the result folder are then from the last check or only partly new, so do not use them. `nh_watch_precheck.py` writes the
reason and the output of a failed self-update to `error.txt` and wakes the operator bot.

In the scripts, these environment variables come before the settings. Use them for a trial only: nhctl and the prompts of the automations do not know them. To change a value
for good, change the setting and make the prompts again.

| Environment variable | Meaning | Without it |
| --- | --- | --- |
| `NH_NHCTL` | path of nhctl | `~/.local/bin/nhctl` |
| `NH_OPERATOR_AGENT` | Agent ID of the operator bot | `operator.agent_id` |
| `NH_HOURLY_DIR` | result folder | `paths.hourly_dir`, or `<state_dir>/operator-hourly` |
| `NH_OWNER` | login of the owner | `owner` |
| `NH_PYTHON` | Python for `nh_hourly_attention.py` in the hourly check | `/usr/bin/python3` |

The result folder is not the folder in which nhctl keeps the baseline of board sync (`paths.state_dir`, `NHCTL_STATE_DIR`). Do not mix them up, or the
baseline moves. The issue repository, and the App whose marks on comments count, cannot be changed with an environment variable. For a trial with another repository, choose another
instance folder with `NHCTL_INSTANCE_DIR`.

The watch scripts use `NH_NHCTL` and `NH_OPERATOR_AGENT` too. `NH_WATCH_DIR` replaces the state folder, and `NH_<key of a setting>` replaces that
setting (for example `NH_WATCH_REQUEST_STALE_DAYS`). Use `NH_WATCH_DIR` for a trial with a copy of the state.

Save the present state as the baseline once. If you skip this, `request` reports every request that is already in progress as new, and `decision` says that
it has no baseline. Everything that is there now counts as handled after this and is never reported, so look at it first. `nhctl setup plan watches` shows it, and `apply` makes the baselines only when the list is
still the same. By hand it is this:

```bash
S=$HOME/.agents/skills/needs-human-operator/scripts
/usr/bin/python3 -I "$S/nh_request_watch.py" init --list
/usr/bin/python3 -I "$S/nh_decision_impact.py" init --list
```

- `"baseline": "fine"`: this watch has a good baseline. Leave it out below, because a new one would drop what still waits in it.
- `issues` is what would count as handled. Go through it. The watches read the newest 200 work requests and the newest 1,000 issues, and so does this list. In a repository with more of them, look for older ones that still
  wait in the browser.
- Only when nothing on the list is needed any more, make the baseline with the `hash` of this list. When something has come in since then, the script stops, and you look again. Without `--expect` it
  would not notice that.

```bash
/usr/bin/python3 -I "$S/nh_request_watch.py" init --expect <hash>
/usr/bin/python3 -I "$S/nh_decision_impact.py" init --expect <hash>
```

Try the precheck (it really runs self-update and board sync):

```bash
/usr/bin/python3 -I "$S/nh_watch_precheck.py" --name hourly --hourly request decision question; echo "exit code $?"
cat "${NH_HOURLY_DIR:-$(nhctl config get paths.hourly_dir)}/board-sync.json"
/usr/bin/python3 -I "$S/nh_hourly_attention.py" --list
```

Exit code 0 of the precheck wakes the bot, 1 skips the run. The last command prints the numbers of the open issues in which a comment of the owner waits for an
answer, by the rule above. These are not the issues that wait for the owner (Needs Human).

Create the automation:

```bash
nhctl config render "$T/nh-hourly-prompt.md" --set ITEM="<item>" > <instance-dir>/tmp/nh-hourly-prompt.md
orca automations create --bot "<bot>" --name "needs-human hourly sync" \
  --trigger "FREQ=HOURLY;BYMINUTE=0" --timezone <IANA time zone, such as Europe/Berlin> \
  --precheck "/usr/bin/python3 -I $S/nh_watch_precheck.py --name hourly --hourly request decision question" \
  --precheck-timeout 180 --runs-in chat --results-to chat --missed-run-grace-minutes 720 \
  --prompt "$(cat <instance-dir>/tmp/nh-hourly-prompt.md)" --json
```

- `--precheck-timeout 180`: the default of 60 seconds is short for self-update, board sync and one query for each open issue.
- Orca skips the run without waking the bot when a precheck exceeds this limit. So `nh_watch_precheck.py` stops itself earlier, at `--budget` (150 seconds
  by default), and wakes the operator bot. If the limit is exceeded again and again because there are many issues, raise both, and
  always keep `--budget` below `--precheck-timeout`.
- The `question` watch reads all comments of the open issues at each check. It follows only what was marked with `issue comment --forwarded-to`. Older
  questions that were forwarded without that mark are not followed.
- `--runs-in chat`: all runs continue in one Chat of the bot, so you can see there why it was woken and what it did before.

Check: in `orca automations runs --id <automation ID>`, the hours with nothing to do appear as `skipped_precheck`. `orca automations run --id <automation ID>`
skips the precheck and starts at once, which is useful to try the prompt. Results of a watch that were already taken do not come up again, but the
result of board sync stays in `<hourly-dir>` until the next check. So try it when the last check did not change the labels of an
issue.

### Sessions that wait for an answer (optional)

When a project agent asks the owner something in its session and waits for a long time, this watch has the question filed as an issue. The Registry decides what is
watched: for each project of an agent with a registered workspace, every workspace of the repository named in `orca.repo`. Without
`orca.repo`, only the registered folders and what is below them. It uses the same time as the rule in the global instructions (step 7).
When you change `watch.agent_wait.idle_minutes`, render the needs-human section of the global instructions again too.

The watch finds a question by its words (`watch.agent_wait.question_pattern`), and no list of words is complete. It backs up the rule that an agent files
its open questions itself. It does not replace that rule.

The operator bot is not woken when every question in the last message is already in an open Needs Human issue. Only two cases
count as certain:

- a note that asks to answer in that issue, or says that the answer is awaited there
- a sentence that is, word for word and with the same links, the title of the issue, or a question that stands alone in the field of the form with the question or the action (in an issue without headings: alone in its
  body). In a list that has only questions, each ending with a question mark, every question counts alone. The sentence has to have at least 40 characters in English, or 15 in Korean, because a short question such as "May I go on?" could be about anything. In
  a sentence with both languages, the one with more letters counts

A question in other words wakes the bot, even when the issue asks the same. "Shall I merge PR #12?" is not found in an Approval with the title "Merge
PR #12", because that Approval may be about another branch, a trial or a later time. The bot reads the issue and sees whether anything is left to file.

Every other sentence has to be a link to that issue or to a pull request that it names, a note that something was registered in that issue, or one of
the fixed sentences that say that work is finished, such as "The verification is done." Reports of finished work have to be in a separate paragraph from questions and requests for a reply. Next to a question, only a link to the one pull request that the
question of the issue is about is accepted, and no link to one of its comments or commits. With any other sentence, or when an issue cannot be read, the bot is woken. So a session with a long message is almost always reported. Sessions that were left out are in
`<watch-dir>/agent-wait/covered.json`. If Orca still lists one of them, idle with the same message, after its issue was closed, the bot is woken.

For sessions that Orca runs as chat, `orca worktree ps` gives only the first 200 characters of the last message. The watch then reads the whole message
with `orca agent read`. If that fails, the bot is woken once for that session, because the missing part may have a question.

```bash
nhctl config render "$T/nh-agent-wait-prompt.md" --set ITEM="<item>" \
  --set INSTANCE_RULES="No extra rules for this instance." > <instance-dir>/tmp/nh-agent-wait-prompt.md
orca automations create --bot "<bot>" --name "needs-human waiting sessions" \
  --trigger "5,15,25,35,45,55 * * * *" --timezone <IANA time zone> \
  --precheck "/usr/bin/python3 -I $S/nh_watch_precheck.py --name agent-wait --budget 90 agent-wait" \
  --precheck-timeout 120 --runs-in chat --results-to chat \
  --prompt "$(cat <instance-dir>/tmp/nh-agent-wait-prompt.md)" --json
```

### Changes of project issues (optional)

When the issue of work in progress changes (requirements, state, new comments), this watch tells the session that works on it. If you register a repository, it also sees
new issues and merged pull requests. It reads with the `gh` login of the owner and writes nothing. The two sections below, new issues and
fixes in upstream repositories, use this automation as well.

```bash
/usr/bin/python3 -I "$S/nh_issue_watch.py" add <repository> <number> [<item number> ["<note>"]]
/usr/bin/python3 -I "$S/nh_issue_watch.py" add-repo <repository> [<item number> ["<note>"]]

nhctl config render "$T/nh-issue-watch-prompt.md" \
  --set INSTANCE_RULES="No extra rules for this instance." > <instance-dir>/tmp/nh-issue-watch-prompt.md
orca automations create --bot "<bot>" --name "Project issue changes" \
  --trigger "10,40 * * * *" --timezone <IANA time zone> \
  --precheck "/usr/bin/python3 -I $S/nh_watch_precheck.py --name issue --budget 90 issue" \
  --precheck-timeout 120 --runs-in chat --results-to chat \
  --prompt "$(cat <instance-dir>/tmp/nh-issue-watch-prompt.md)" --json
```

- The note can say, for example, which session works on the issue. To give a note without an item number, write `""` for the number.
- If a project waits for a release or a pinned revision of an upstream, use `--name issue --budget 150 issue upstream` in the precheck and set
  `--precheck-timeout` to 180. Reading the issues of one repository can take up to 90 seconds, and with a budget of 90 there would be no time left for
  `upstream`.
- `add` for an issue that is already registered changes only the item number and the note. Changes that were not reported yet are reported at the next
  check.
- Choose times for these two automations that differ from the hourly check (minute 0), so that no watch runs while its self-update replaces the scripts.
- `INSTANCE_RULES` holds the rules that only your instance needs. If they are long, keep them in a file under `config/prompts/` of the instance
  folder and pass them with `$(cat ...)`. If there are none, say so as above.

### New issues (optional)

A new issue in a project repository is handled right away. How far that goes is set for each repository with `new_issues` in `registry/projects.yaml`.

| `new_issues` | What happens |
| --- | --- |
| `report` (default) | the owner is told in one line, nothing else |
| `pr` | without asking the owner, the issue goes to the coordinator session of the project (`coordinator`), which works on it up to a pull request. If the issue needs a decision of the owner first, it asks before it starts. Merging and deploying still need approval |

`nhctl projects` shows the value of each repository.

```bash
nhctl config render "$T/nh-new-issue-prompt.md" > <instance-dir>/tmp/nh-new-issue-prompt.md
orca automations create --bot "<bot>" --name "New issues" \
  --on "github.issue_opened in=<org>/<repository>,<org>/<other repository>" \
  --runs-in chat --results-to chat \
  --prompt "$(cat <instance-dir>/tmp/nh-new-issue-prompt.md)" --json
```

- It can only see repositories in which the GitHub app of Orca is installed (step 8). One automation covers the repositories of several projects. Leave out
  repositories that are registered as upstreams.
- Issues opened with the owner's account do not start an event. Agent sessions open many issues with that account, so the prompt does not hand over such
  issues either.
- Always give `--runs-in chat --results-to chat`. Without them, an automation that starts from an event may answer with a comment on the GitHub issue.
- If you use `pr`, turn on the watch for changes of project issues above as well. An issue that was handed over is added to it, so that the session hears about
  new requirements and comments.
- The procedure, and which issues are not handed over (closed, duplicate, already in progress, assigned to someone else), are in
  `references/new-issues.md` of the skill `needs-human-operator`.

### Fixes in upstream repositories (optional)

When a project waits for a fix in another repository, this has the waiting work continued as soon as the fix is there. The repositories are listed
under `upstreams` in `registry/projects.yaml` (step 12).

| `fixed_when` | Counts as fixed when | How it is noticed |
| --- | --- | --- |
| `pr_merged` (default) | a pull request that changed the product was merged | GitHub event. The `issue` watch finds missed ones |
| `issue_completed` (default) | the issue was closed as completed | GitHub event. The `issue` watch finds missed ones |
| `release` | a published release has the commit that is waited for | `upstream` watch. Also right after the merge of a pull request that prepares or records a release, if there is an event for it |
| `pin_changed` | the pinned revision (`pin`) changed on the default branch | `upstream` watch. Also right after a merge, if there is an event for it |

Orca has no event for GitHub releases (`orca automations trigger-options`). So `release` and `pin_changed` rely on the regular check and are noticed within its
interval, 30 minutes in the example above.

```bash
nhctl config render "$T/nh-upstream-prompt.md" > <instance-dir>/tmp/nh-upstream-prompt.md
orca automations create --bot "<bot>" --name "Upstream fixes" \
  --on "github.pr_merged in=<org>/<engine>" \
  --on "github.issue_opened in=<org>/<engine>" \
  --on "github.issue_closed in=<org>/<engine>" \
  --on "github.comment in=<org>/<engine>" \
  --on 'github.pr_merged in=<org>/<repository with the releases> contains="release"' \
  --runs-in chat --results-to chat \
  --prompt "$(cat <instance-dir>/tmp/nh-upstream-prompt.md)" --json

/usr/bin/python3 -I "$S/nh_issue_watch.py" add-repo <org>/<engine>
/usr/bin/python3 -I "$S/nh_upstream_watch.py" check
/usr/bin/python3 -I "$S/nh_upstream_watch.py" add <project> <org>/<repository with the releases> "<the work that waits>" --commit <SHA> --item <item number>
```

- `add-repo` finds pull requests and issues whose event was missed. `check` saves the present releases and pinned revisions as the baseline. `add` registers
  a commit that work in the project waits for.

- If you use `release` or `pin_changed`, add `upstream` to the precheck of the watch for changes of project issues (above).
- Use `contains="release"` only for a repository that prepares or records its releases in pull requests, and replace it with a word that is in their titles.
- What is being waited for right now is kept in `<watch-dir>/upstream/`. The operator bot changes it with `add` and `remove`. The prompt and the Registry do not
  change for that. `list` shows it. With the waiting work, also write down what to ask for when the fix is there.
- The operator bot never comments, labels, closes, edits or publishes anything in an upstream repository, and does not start work there. No setting changes this rule.
- The procedure is in `references/upstreams.md` of the skill `needs-human-operator`.

## 11. How it all works together

The checks of steps 9 and 10 do not show yet whether an answer reaches your project. So send one question the whole way at the end: open a new session of the agent of your project and have it file a question as in
[the example of the README](../../../README.md#a-short-example). Answer with a comment. When the issue is closed as Decided and the answer has arrived in that session, the installation works.
Without an operator bot, this comes right after step 7. Tell the session that you have answered. It records the answer, and the issue is closed as Decided.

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

**Preventing duplicate deliveries.** When the operator bot handles a comment of the owner on an open issue, it leaves a relay record, which closes the issue, or a comment
by nhctl. The last comment on the issue is then no longer the owner's, and the hourly check does not pick it again. (For later comments on a closed Decision or Approval see the `decision` watch below.) The
check goes by this state and not by a time, because a time could skip an answer that the owner wrote on another issue meanwhile.

Two runs may still look at the same comment at the same time:

- The hourly check does not pick comments that were written or edited less than 10 minutes ago.
- `nhctl decision relay` locks each issue and records the same answer only once. The second run is told that it is already recorded.
- Only the run that got the right to send with `nh_decision_impact.py claim` forwards a decision. It does not get that right while there is a later comment of the owner that nobody
  checked, when the issue was reopened, or when an issue that was not made with nhctl does not say clearly which agent needs the decision.
  In the last case the operator bot finds out which agent it is and runs `claim <number> --to <Agent ID>`.
- A question or an instruction has no such lock. The run sends it and then marks that on the issue with `--forwarded-to`. If two runs overlap there, or one stops in between, the agent may get it twice.

**Finding undelivered decisions.** A run may stop after it recorded a decision and before it forwarded it. The `decision` watch of the hourly check wakes the operator bot in three cases: the requesting agent needs a decision, and
there is no mark of its delivery `watch.decision.grace_minutes` (20 by default) after it was recorded; a record was interrupted; or the owner wrote or edited a comment
after the decision. It looks for the mark only on decisions that were recorded, or claimed for sending, after `init` saved the baseline (step 10).

Limits:

- On open issues the hourly check finds only the comments that step 10 describes: the last one, apart from those of the sync, and comments that the owner edited after it. When the event of a comment was lost and somebody
  else commented before the check, the check does not find it. If a comment of the owner gets no reaction, look in Recent Deliveries of the App and send
  the event again with Redeliver (GitHub allows that for 3 days), or tell the operator bot the number of the issue.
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

**Related issues.** A decision can change the premises or options of another open issue. Agents record such relations with `--blocked-by` and `--related` when they file an
issue. For every decision, the operator bot looks at all dependencies, related issues and mentions again with
`nhctl issue related <number> --json`. If something changed, it leaves a note on that issue and has the agent that asked correct its question. It records a relay
there too only when the words of the owner clearly answer that issue as well.

**Work requests.** The operator bot hears about a work request that the owner opened with the form through the webhook, and about one that an agent filed with nhctl at
the hourly check. A request from the form starts as Draft. The operator bot checks the project and puts the draft into the structure of a request (`issue edit`). If only the
structure changed, it sets the request to Ready. If it added its own interpretation, it first asks the owner about that part only (Needs Human) and sets Ready after the
answer. Then it chooses the receiving agent, records it with
`nhctl request route` and hands the request to that session. A request that an agent filed starts as Ready. The receiving agent takes it with
`nhctl request accept` when it is Ready, does the work, and closes it as Resolved with the result and links. Requests in progress that did not change for a long time are listed in
the result of the hourly check.

**When the owner answers directly in an agent session.** If the owner explicitly answers a Decision or Approval there, the agent that got the answer records it at once with
`nhctl decision relay` (skill `needs-human-agent`). If another agent had asked, the operator bot forwards the decision to that one. An agent cannot write on issues of
another project, also not on its own question after it was moved to the tool project. Then it asks the owner to write the answer as a comment on the issue, and the operator bot records it. Work requests have no relay record: the
agent that has the request sets it back to In Progress with the owner's words, or closes it when the owner canceled it.

**When no session can receive an answer.** If no running session matches the agent that asked, or more than one does, the operator bot does not guess and sends nothing. It
says so on the issue and tells the owner. The answer stays on the issue, where a session that starts later can read it with `nhctl decision show`.

## 12. Adding a project

`nhctl setup plan project` does items 1, 2, 3 and 5 for a project with one agent, `plan forms` does item 4 and `plan rules` item 6 ([install.md, "Changing something later"](install.md#changing-something-later)). Items 7 and 8 stay with
you, and so do the options in the tables.

By hand, change these files in another checkout of the issue repository, or on a branch in the instance folder. nhctl works with the files of the instance folder as they are. If you
use another checkout, run `export NHCTL_INSTANCE_DIR=<absolute path of that checkout>` first in the terminal in which you work. Then the checks below and
the commands of step 5 read that checkout. Write the forms there too: use its path for `<instance-dir>` in step 5. Run `unset NHCTL_INSTANCE_DIR` at the end.

1. Add the project to `registry/projects.yaml`: key, label, board option, coordinator session (`coordinator`), its repositories, `write_back` (the repository that
   gets a conclusion when the owner asks for it, and the agent that writes it), the Orca repository and the paths of the workspaces. Add the options below if you need them. Without
   them the defaults apply. With a wrong value nhctl stops and says why. `nhctl projects` shows the result.

   | Option | Meaning | Default |
   | --- | --- | --- |
   | `repositories[].new_issues` | how far to go with a new issue without asking (`report`, `pr`). See "New issues" in step 10 | `report` |
   | `repositories[].merge_audit_authors` | GitHub logins whose pull requests the merge audit looks at (the operator bot checks that merged pull requests had an approval, see item 8). For a repository in which other people merge their own pull requests: list only the accounts that need an approval on record. Only accounts of people are accepted. Whether an account exists is not checked | all pull requests |
   | `repositories[].merge_audit_exceptions` | pull requests that the merge audit does not report although they were merged without an approval on record. Give the changed files (`paths`, `except_paths`) and a condition (`condition`). This gives no right to merge | none |
   | `upstreams[]` | repositories whose fixes the project waits for, and what counts as fixed. See "Fixes in upstream repositories" in step 10 | none |

2. Add the agents to `registry/agents.yaml`: an ID `<key>:<engine>:<role>`, one line about what the agent does (`description`, which the operator bot reads to choose the agent for a
   work request), the key of the workspace, the title of the terminal, and the permissions
   (`[create, comment, edit, accept, triage, resolve, relay]`). Name one session as `coordinator` and `write_back.writer`. A project with a single session
   uses that session for both, so you do not need an extra one.
3. Create the label `project:<key>` (command in step 2). On the web page of the board, add an option to the field Project. Its name is the `board_option` of the project,
   which is `<key>` without `project:`.
4. Make the issue forms again (step 5, "Making the issue forms", without the commit at its end: that comes with item 5). `nhctl config check` compares their choices with the Registry.
5. Open a pull request with these changes in the issue repository and merge it. Then the operator bot runs `nhctl self-update`. If you worked on a branch
   in the instance folder, switch it back to `main` first: self-update refuses a folder on another branch.
6. Add the project to the scope of the needs-human section in the global instructions.
7. Send the coordinator session a message (`orca orchestration send --to <terminal handle> --type handoff --subject "<subject>" --body-file <file>`) that says:
   - Read the needs-human section of the global instructions, the skill `needs-human-agent` and `docs/manual/en/commands.md` of the tool folder.
   - Check in the workspace that `nhctl whoami` prints your Agent ID.
   - Write to the issue repository only with `nhctl`. Go on using `gh` for the project repository.
   - File what the owner has to choose as a Decision, and permission for an action as an Approval. When a pull request waits only for the owner to mark it ready or
     merge it (reviews and checks are done), the session that made it files an Approval at once. The body has the full link of the pull request
     (`https://github.com/<org>/<repo>/pull/<number>`), the decisions it implements, the results of checks and reviews, and the risks. The summary of
     the decision request has the full link too, because a bare `#<number>` points to an issue of the issue repository. Link the decisions it implements with
     `--related`.
   - When the owner approves, record it with relay. The agent that made the pull request merges it. Right before that, it checks the approval with
     `nhctl decision show` (item 8), brings in the latest main, resolves conflicts and waits for the
     checks to pass. Commits made this way are covered by the approval and noted on the issue. If the behavior changes, ask for approval again. After the merge,
     leave the full link of the pull request and the merge commit on the issue. Never merge without an approval on record.
   - Move questions that still wait for the owner to the issue repository, and tell the other sessions of the project (`references/coordinator.md` of the skill).
   - Report with `orca orchestration reply` which issues you created, what you did not move and why, and what blocks you.
8. Merging approved pull requests: only for an Approval that was approved in the issue repository and closed as Decided does the owner leave marking the pull request ready and merging
   it to the agent that made it. The template of the needs-human section has this delegation and the checks before a merge. In `nhctl decision show`, the issue is closed as Decided, the
   current record is this approval, and no later comment of the owner changes or stops it. The pull request is the one in the issue, and its checks passed. Do not use a permission rule that lets every agent merge. The operator bot checks for each merged pull
   request that there is an approved Approval ("Merge audit" in `references/owner-actions.md` of the skill `needs-human-operator`). In a repository that you share with
   other people, name the accounts to look at with `merge_audit_authors`. If some pull requests need no approval, describe them narrowly with `merge_audit_exceptions`.

Check: `nhctl whoami` prints the right Agent ID in every workspace, and the issues that were moved are in the view Needs me of the board.

## 13. Troubleshooting

| Symptom | What to look at and what to do |
| --- | --- |
| The owner commented, but no run started | Look at the delivery and the response code in the App under Advanced → Recent Deliveries. If there is no delivery, check that the webhook is Active, the URL and the events under Subscribe to events. If the response is 200 but there is no run, `orca webhooks check --hook <hook ID>` shows whether the call matched the `where=` filters (login of the sender, name of the repository, event header). When the cause is gone, send the event again with Redeliver. The hourly check also finds a missed comment, but not every one ("Limits" in step 11). |
| The GitHub events of Orca do not start from what the owner does | Orca works that way. What the owner does arrives through the webhook of the App (steps 8 and 9). |
| `nhctl self-update` refuses | `checkouts` in the output of `nhctl self-update --json` names the folder and the `reason`: it is not on its branch (`release` for the tool, `main` for the instance), files in git were changed, it cannot be fast-forwarded, or git takes it for a part of another repository. The operator bot does not delete or revert local changes. It tells the owner. |
| The automatic permission check of Claude Code refuses a decision that was forwarded | In auto mode it does not treat a decision of the owner that another agent passed on as an instruction of the owner. Do not work around it and do not hand the work to another agent. The owner gives the instruction directly in that session. Do not weaken the check with an allow rule. For merging approved pull requests see step 12. |
| The address of the webhook changed (the automation was created again, or the key was rotated) | Copy the new address with Copy URL on the card, enter it in the webhook settings of the App and save. Check for a 200 with Redeliver under Recent Deliveries or with a trial comment. Redeliver the events that failed until then too. |
| The operator bot is woken because of an `error.txt` | A watch did not finish. Look at the exit code and the output in `<watch-dir>/<watch>/error.txt`. "the time limit was exceeded": see `--budget` in step 10. "The lock was not free": another run was active, and the next check does it again. "Could not read the state file": correct the permissions or the content of the file it names. Only that watch stopped, so that its baseline and the results that nobody took are not overwritten. If there is a `precheck/<automation>/error.txt`, check that `nhctl config show` works and look at the precheck command of the automation. The file is deleted when the watch ends normally again. |
| `nh_hourly_attention.py --list` prints `-1` | It could not read GitHub or the settings. Check `gh auth status`, the network and `nhctl config show`. The precheck wakes the operator bot in this case. |
| nhctl does not find the instance folder | `nhctl setup status` shows which folder it looks at and what is left to do there. Write the absolute path of the instance folder into `~/.config/needs-human/instance`. |
| A step of `nhctl setup` stops, or its state is `blocked` or `unknown` | It says what it found and what to do. The usual cases are in [install.md, "When a step stops"](install.md#when-a-step-stops). What is done already stays, and the same step goes on from there. |
| A command fails with 404 although the repository is there | The App cannot see the repository. Open the page of the installation (`nhctl setup status installation` has the address). Under Repository access, the issue repository has to be chosen. Click **Save**: without it a new choice does not count. When the App works for other repositories, do not take them away: [install.md, step 4](install.md#4-the-github-app) says what to do. |
| nhctl stops because an environment variable "is no longer used" | It has a name from an earlier version. Unset it and use the variable that the message names. A precheck of an automation says it only on stderr, and then no check ran. If another program needs the variable, start the precheck with `env -u <variable>`. |
| A command refuses a number that "is not an issue of this repository" | The number was written with the name of another repository. If the issue was transferred, look up its new number in the issue repository. |
| A command fails with `HTTP 301` | GitHub redirects to another address: the repository was renamed, or the issue was transferred to another one. nhctl does not follow it. Check the setting `repository` and the number of the issue. If this happened during `decision relay`, look at the comments of the issue and then finish the record with `nhctl decision resume`. |
| nhctl stops with "Instance settings ...: fill in ..." or "... is missing" | A placeholder (`<...>`) is left in `config/instance.yaml`, or a key is not there. Fill in the key it names and check with `nhctl config show`. |
| nhctl says "The default Python does not work" | The command ran with the other Python that the message names. Follow `How to repair it:` in the message and it goes away. Until then every command searches again and is a little slower. |
| nhctl stops with "No usable Python interpreter found." or "The interpreter specified by NHCTL_PYTHON does not work, ..." | It gives the reason for every Python that it checked. Run `<tool-dir>/install.sh`, or set `NHCTL_PYTHON` to a Python that has the packages. |
| A library or the program of the default Python is damaged, and nhctl stops with that error | nhctl cannot tell why a Python that it already started ended, so it does not look for another one. Install that Python again. Until then set `NHCTL_PYTHON` to another one. |
| nhctl or a script stops because a folder "is the state folder of ..., so it is not used for ..." (or "is the result folder of ...") | Another issue repository uses this folder. Set `paths.state_dir` (and `paths.hourly_dir` and `paths.watch_dir`, if you set them) to another folder in the instance settings. If you only renamed the repository, write its new name into `repository.txt` of that folder. |
| The hourly check woke the operator bot, but `<hourly-dir>` has the results of the check before | The precheck could not read the settings or use the result folder, so it did not run board sync. Follow `<watch-dir>/hourly/error.txt`. If there is no such file, the settings could not be read. `nhctl config check` shows the problem. |
| A command says that an ID "is a former ID" | It still works, because the ID is in `aliases` in `registry/agents.yaml`. Give `--agent` the ID that the message names after `Use`, and it goes away. If it is the ID of the operator bot, render the prompts of the automations again (steps 9 and 10). |
| The board and the labels differ | `nhctl --agent <operator-id> board sync --dry-run` shows what would change, and whether the board or the labels are changed. If that is right, run `board sync`. |

## 14. Removing needs-human

1. While nhctl still works, note what belongs to this installation:
   - `nhctl setup status webhook` and `nhctl setup status automations` show the IDs of the automations, as long as `operator.bot` is in the settings. The optional ones that you made by hand in step 10 are not in this list. `orca automations list` shows all.
   - `nhctl config show` shows the folders `paths.state_dir`, `paths.hourly_dir` and `paths.watch_dir`, the service and the account of the Keychain item (`github_app.keychain`), and the files in `paths.rules_files`.
   - Two things belong to this installation only under a condition: the file `~/.config/needs-human/instance` when it names `<instance-dir>`, and the link `~/.local/bin/nhctl` when it leads into `<tool-dir>`. Look at both.
   - `~/.config/needs-human/setup.lock` belongs to all installations of this user together. Leave it: it takes no space, and setup may have found it there already, as a file of somebody else.
   - When this user has another installation, for example a trial, compare its settings with these. A folder, a Keychain item, a bot or a tool folder that both use stays.
2. Delete these automations in Orca, by their IDs, and then the webhook settings of the App. Delete the bot only if you made it for this and nothing else.
3. Remove the needs-human section of `<repo>` from the global instructions. When `nhctl setup plan rules` wrote it, it is everything from the line `<!-- needs-human rules: <repo> -->` to the line
   `<!-- end of needs-human rules: <repo> -->`. Remove the links of the skills: `<tool-dir>/skills/install.sh --uninstall` (with the same `--source` as in step 6, if you
   used it)
4. Uninstall the App and delete it (GitHub Settings → Developer settings → GitHub Apps → Edit → Advanced). Delete its key from the Keychain:
   `security delete-generic-password -a <keychain-account> -s <keychain-item>`, with the values from item 1
5. Delete what belongs to this installation alone (item 1), each by its whole path: the three folders, the file, the link and the tool folder. When you had chosen a folder that also has other files in it, delete only
   those of needs-human. The state folder also has the notes of `nhctl setup` and copies of your global instructions from before each change (`setup/backup`).
6. The issue repository and the board hold your decisions. Keep them, archive the repository, or delete both on GitHub. The instance folder is only a checkout of the repository. Before you delete it, look
   for files and commits that are only there: `git status --ignored` (the files in `tmp/` are ignored) and `git log --branches --not --remotes`.
