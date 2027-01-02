# Setting up needs-human

How to set up needs-human by hand, step by step, with a check for each step. What was in steps 11 to 14 of this page has moved. The headings are still here and say where it is. Which page to read for what is in
[the list of documents](../../../README.md#documents).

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
| `<item>` | item in Orca in which the operator bot keeps its log. Make it before step 9, in the chat of the bot: `orca bot item add --title "needs-human log"`. Without an item, write `this chat` for `<item>` in steps 9 and 10 and in [watches.md](watches.md) | `operator.log_item` (optional) | `item 7` |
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
again (steps 7, 9 and 10, and the optional [watches](watches.md)).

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
- When you [add a project](operations.md#adding-a-project), tell the agents yourself what item 7 there says. `orca orchestration send` needs Orca.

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
    as its `coordinator`. For the entry of a project see [operations.md, "Adding a project"](operations.md#adding-a-project).
  - The pilot project is called `example` in both Registry files. This is an ordinary value and not a placeholder, so nothing tells you when it is left. Replace it with
    `<key>` in `key`, `name`, `label` (`project:<key>`), `board_option`, `project` and in every Agent ID (`<key>:claude:main`, also under `coordinator` and
    `writer`), and set `terminal_title`, `orca.repo`, `orca.root` and `orca.workspaces` to what they are in Orca. Delete the second agent (`example:claude:api`)
    and its workspace `api` if you have only one session. For Codex, write `codex` instead of `claude` in the Agent ID, wherever it stands, and in `engine`. `repositories` and `write_back` of the project are optional: delete them, or keep only the repositories that you have.
    The operator bot reads the merged pull requests of the ones that you keep (item 8 of ["Adding a project"](operations.md#adding-a-project)). Steps 2 and 3 create the label and the board option with the same names.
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

- **Updates.** `nhctl self-update` updates the tool folder and the instance folder. The operator bot runs it every hour, by default for both folders. How to have the tool updated only when you say so, and what you do without the bot: [operations.md, "Updating"](operations.md#updating).
- **Immediate update of the board.** A command that files an issue or changes its labels or status updates the board when it ends: [commands.md](commands.md#immediate-update-of-the-board).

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
- The section lets the agent that made a pull request merge it after your approval. To keep that to yourself, add a line of your own ([install.md, step 5](install.md#5-watches-skills-rules)), and say the same in the message to a coordinator session (item 7 of ["Adding a project"](operations.md#adding-a-project)).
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
| `INSTANCE_RULES` | `--set INSTANCE_RULES="..."`: rules that only your instance needs, for the prompts of two optional [watches](watches.md). It cannot be empty, so say that there are none |

- If a slot stays empty, nothing is printed. The command names the slot and ends with 1.
- When you change `language` or `operator.language`, render all prompts and the section for the global instructions again. If the sessions then ask in
  a language other than English or Korean, also change `watch.agent_wait.question_pattern`.
- Keep the results in `tmp/` of the instance folder, which git ignores.

## 8. Connecting Orca

Only the optional automations for [new issues](watches.md#new-issues-optional) and [upstream repositories](watches.md#fixes-in-upstream-repositories-optional) need this connection. If you want neither, go on with step 9.

Add the owner's account and `<repo>` to the GitHub connection of Orca (in the settings of Orca). To check the connection, ask the operator bot in
its chat to run `orca bot connectors`. The command shows the connections of the bot in whose chat it runs.

**It does not replace the webhook of step 9.** The GitHub events of Orca do not start from comments, closing or labels by the owner, because the bots work with
the owner's account. They do start from comments of agents (the App). But in the issue repository it is exactly the owner's comments and closed issues
that matter. So the App sends the issue events directly to an address of an Orca automation (step 9).

## 9. The webhook

### Create the automation

Run `orca automations create` in this step and in step 10 in your own terminal, in an ordinary session or in the Home Chat of the bot, not in another chat of the bot ([why](install.md#in-which-session)).

`$T` was set in step 7, and step 10 sets `$S`. Set them again when you open a new terminal. An agent may use a new shell for every call: then the lines that set them stand in the same call, above the command, each on a line of its own.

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

The precheck of every automation runs only the watches that you name. This step makes the hourly check with the watches `request`, `decision` and `question`. What each watch reports, where the results and errors are, and which
environment variables the scripts know is in [watches.md](watches.md).

### Hourly check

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
answer, by the rule in [watches.md](watches.md#what-the-hourly-check-does). These are not the issues that wait for the owner (Needs Human).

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
- `--runs-in chat`: all runs continue in one Chat of the bot, so you can see there why it was woken and what it did before.

Check: in `orca automations runs --id <automation ID>`, the hours with nothing to do appear as `skipped_precheck`. `orca automations run --id <automation ID>`
skips the precheck and starts at once, which is useful to try the prompt. Results of a watch that were already taken do not come up again, but the
result of board sync stays in `<hourly-dir>` until the next check. So try it when the last check did not change the labels of an
issue.

### Sessions that wait for an answer (optional)

Has the open question of a session filed as an issue when the session has waited for a long time. `nhctl setup plan automations --with agent-wait` can make it too. How it works and the commands: [watches.md](watches.md#sessions-that-wait-for-an-answer-optional).

### Changes of project issues (optional)

Tells a session when the issue that it works on changes. The next two use its automation as well. The commands: [watches.md](watches.md#changes-of-project-issues-optional).

### New issues (optional)

Reports a new issue in a project repository, or hands it to the coordinator session. The commands: [watches.md](watches.md#new-issues-optional).

### Fixes in upstream repositories (optional)

Has the work continued that waits for a fix in another repository. The commands: [watches.md](watches.md#fixes-in-upstream-repositories-optional).

## 11. How it all works together

The checks of steps 9 and 10 do not show yet whether an answer reaches your project. So send one question the whole way at the end: open a new session of the agent of your project and have it file a question as in
[the example](how-it-works.md#an-example-with-the-commands). Answer with a comment. When the issue is closed as Decided and the answer has arrived in that session, the installation works.
Without an operator bot, this comes right after step 7. Tell the session that you have answered. It records the answer, and the issue is closed as Decided.

What happens on the way, and what does not reach its goal by itself, is in [how-it-works.md](how-it-works.md).

## 12. Adding a project

The items 1 to 8 are in [operations.md, "Adding a project"](operations.md#adding-a-project).

## 13. Troubleshooting

The table of symptoms is in [operations.md, "Troubleshooting"](operations.md#troubleshooting).

## 14. Removing needs-human

What to delete, and in which order, is in [operations.md, "Removing needs-human"](operations.md#removing-needs-human).
