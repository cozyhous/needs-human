# Running needs-human

What comes after the installation: updating, adding a project, finding out why something does not work, and removing it. All pages are in [the list of documents](../../../README.md#documents). The placeholders (`<...>`) are explained in [setup.md](setup.md#placeholders-and-settings).

## Updating

- **With an operator bot** you do nothing. The hourly check runs `nhctl self-update --automatic`, which brings the tool folder to the newest version on the branch `release`, and the instance folder to `main`. The bot also does this right after it sees a merge in one of the two repositories.
  If you want to see first what has changed, [turn off the automatic updates of the tool](#automatic-updates-of-the-tool).
- **Without an operator bot,** run `nhctl self-update` yourself now and then. The other commands write a line to stderr when a folder is behind.
- The links of the skills lead into the tool folder, so the skills are updated too.
- After an update, `nhctl setup status` shows whether a prompt, an issue form or the section in your global instructions has changed. Those are copies, which no update changes by itself.

When an update is refused, and what exactly the command does, is in [commands.md, "Updates"](commands.md#updates).

### Automatic updates of the tool

With an operator bot, you choose how new versions of the tool reach this Mac:

| `update.automatic` | What happens |
| --- | --- |
| `true` (default, recommended) | The hourly check updates the tool folder. You get a fix at once, but new code of this repository runs on your Mac before you have looked at it |
| `false` | The tool folder stays as it is. The operator bot tells you once about each new version. You can look at the changes first, but you also get fixes later |

```bash
nhctl setup plan settings --set update.automatic=false
```

Run the `apply` line that it prints, and then `nhctl setup status`. The prompt of the hourly check and the section in your global instructions say how the tool is updated, so the steps `automations` and `rules` are to be done again. Do the same when
you switch back with `--set update.automatic=true`.

With `false`:

- The bot says how to see the changes: `git -C <tool-dir> log HEAD..<commit>`. To update, tell the bot: it installs exactly the version that it told you about. Or run `nhctl self-update` yourself: that always brings the newest version, whatever the setting says.
- The instance folder is updated as before, because it has only your own settings, Registry and forms.
- When nhctl cannot find out what the setting says, because the file is not there or the value is wrong, the hourly check does not update the tool and reports that as a failure.
- A version that waits is no failure. `nhctl setup health` accepts it too.

## Adding a project

`nhctl setup plan project` does items 1, 2, 3 and 5 for a project with one agent, `plan forms` does item 4 and `plan rules` item 6 ([install.md, "Changing something later"](install.md#changing-something-later)). Items 7 and 8 stay with
you, and so do the options in the tables.

By hand, change these files in another checkout of the issue repository, or on a branch in the instance folder. nhctl works with the files of the instance folder as they are. If you
use another checkout, run `export NHCTL_INSTANCE_DIR=<absolute path of that checkout>` first in the terminal in which you work. Then the checks below and
the commands of [step 5 of setup.md](setup.md#making-the-issue-forms) read that checkout. Write the forms there too: use its path for `<instance-dir>` in step 5. Run `unset NHCTL_INSTANCE_DIR` at the end.

1. Add the project to `registry/projects.yaml`: key, label, board option, coordinator session (`coordinator`), its repositories, `write_back` (the repository that
   gets a conclusion when the owner asks for it, and the agent that writes it), the Orca repository and the paths of the workspaces. Add the options below if you need them. Without
   them the defaults apply. With a wrong value nhctl stops and says why. `nhctl projects` shows the result.

   | Option | Meaning | Default |
   | --- | --- | --- |
   | `repositories[].new_issues` | how far to go with a new issue without asking (`report`, `pr`). See ["New issues"](watches.md#new-issues-optional) | `report` |
   | `repositories[].merge_audit_authors` | GitHub logins whose pull requests the merge audit looks at (the operator bot checks that merged pull requests had an approval, see item 8). For a repository in which other people merge their own pull requests: list only the accounts that need an approval on record. Only accounts of people are accepted. Whether an account exists is not checked | all pull requests |
   | `repositories[].merge_audit_exceptions` | pull requests that the merge audit does not report although they were merged without an approval on record. Give the changed files (`paths`, `except_paths`) and a condition (`condition`). This gives no right to merge | none |
   | `upstreams[]` | repositories whose fixes the project waits for, and what counts as fixed. See ["Fixes in upstream repositories"](watches.md#fixes-in-upstream-repositories-optional) | none |

2. Add the agents to `registry/agents.yaml`: an ID `<key>:<engine>:<role>`, one line about what the agent does (`description`, which the operator bot reads to choose the agent for a
   work request), the key of the workspace, the title of the terminal, and the permissions
   (`[create, comment, edit, accept, triage, resolve, relay]`). Name one session as `coordinator` and `write_back.writer`. A project with a single session
   uses that session for both, so you do not need an extra one.
3. Create the label `project:<key>` (command in [step 2 of setup.md](setup.md#labels)). On the web page of the board, add an option to the field Project. Its name is the `board_option` of the project,
   which is `<key>` without `project:`.
4. Make the issue forms again ([step 5 of setup.md, "Making the issue forms"](setup.md#making-the-issue-forms), without the commit at its end: that comes with item 5). `nhctl config check` compares their choices with the Registry.
5. Open a pull request with these changes in the issue repository and merge it. Then the operator bot runs `nhctl self-update --automatic`. If you worked on a branch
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

## Troubleshooting

| Symptom | What to look at and what to do |
| --- | --- |
| The owner commented, but no run started | Look at the delivery and the response code in the App under Advanced → Recent Deliveries. If there is no delivery, check that the webhook is Active, the URL and the events under Subscribe to events. If the response is 200 but there is no run, `orca webhooks check --hook <hook ID>` shows whether the call matched the `where=` filters (login of the sender, name of the repository, event header). When the cause is gone, send the event again with Redeliver. The hourly check also finds a missed comment, but not every one (["When an answer cannot be delivered"](how-it-works.md#when-an-answer-cannot-be-delivered)). |
| The GitHub events of Orca do not start from what the owner does | Orca works that way. What the owner does arrives through the webhook of the App ([steps 8 and 9 of setup.md](setup.md#8-connecting-orca)). |
| `nhctl self-update` refuses | `checkouts` in the output with `--json` names (for the hourly check: in `<hourly-dir>/self-update.json`) the folder and the `reason`: it is not on its branch (`release` for the tool, `main` for the instance), files in git were changed, it cannot be fast-forwarded, or git takes it for a part of another repository. The operator bot does not delete or revert local changes. It tells the owner. |
| The automatic permission check of Claude Code refuses a decision that was forwarded | In auto mode it does not treat a decision of the owner that another agent passed on as an instruction of the owner. Do not work around it and do not hand the work to another agent. The owner gives the instruction directly in that session. Do not weaken the check with an allow rule. For merging approved pull requests see item 8 of ["Adding a project"](#adding-a-project). |
| The address of the webhook changed (the automation was created again, or the key was rotated) | Copy the new address with Copy URL on the card, enter it in the webhook settings of the App and save. Check for a 200 with Redeliver under Recent Deliveries or with a trial comment. Redeliver the events that failed until then too. |
| The operator bot is woken because of an `error.txt` | A watch did not finish. Look at the exit code and the output in `<watch-dir>/<watch>/error.txt`. "the time limit was exceeded": see `--budget` in [step 10 of setup.md](setup.md#hourly-check). "The lock was not free": another run was active, and the next check does it again. "Could not read the state file": correct the permissions or the content of the file it names. Only that watch stopped, so that its baseline and the results that nobody took are not overwritten. If there is a `precheck/<automation>/error.txt`, check that `nhctl config show` works and look at the precheck command of the automation. The file is deleted when the watch ends normally again. |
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
| A command says that an ID "is a former ID" | It still works, because the ID is in `aliases` in `registry/agents.yaml`. Give `--agent` the ID that the message names after `Use`, and it goes away. If it is the ID of the operator bot, render the prompts of the automations again ([steps 9 and 10 of setup.md](setup.md#9-the-webhook), and the optional [watches](watches.md)). |
| The board and the labels differ | `nhctl --agent <operator-id> board sync --dry-run` shows what would change, and whether the board or the labels are changed. If that is right, run `board sync`. |

## Removing needs-human

1. While nhctl still works, note what belongs to this installation:
   - `nhctl setup status webhook` and `nhctl setup status automations` show the IDs of the automations, as long as `operator.bot` is in the settings. The optional ones that you made by hand ([watches.md](watches.md)) are not in this list. `orca automations list` shows all.
   - `nhctl config show` shows the folders `paths.state_dir`, `paths.hourly_dir` and `paths.watch_dir`, the service and the account of the Keychain item (`github_app.keychain`), and the files in `paths.rules_files`.
   - Two things belong to this installation only under a condition: the file `~/.config/needs-human/instance` when it names `<instance-dir>`, and the link `~/.local/bin/nhctl` when it leads into `<tool-dir>`. Look at both.
   - `~/.config/needs-human/setup.lock` belongs to all installations of this user together. Leave it: it takes no space, and setup may have found it there already, as a file of somebody else.
   - When this user has another installation, for example a trial, compare its settings with these. A folder, a Keychain item, a bot or a tool folder that both use stays.
2. Delete these automations in Orca, by their IDs, and then the webhook settings of the App. Delete the bot only if you made it for this and nothing else. When an agent does these steps in a chat of this bot, delete the bot at the very end.
3. Remove the needs-human section of `<repo>` from the global instructions. When `nhctl setup plan rules` wrote it, it is everything from the line `<!-- needs-human rules: <repo> -->` to the line
   `<!-- end of needs-human rules: <repo> -->`. Remove the links of the skills: `<tool-dir>/skills/install.sh --uninstall` (with the same `--source` as in [step 6 of setup.md](setup.md#6-installing-the-skills), if you
   used it)
4. Uninstall the App and delete it (GitHub Settings → Developer settings → GitHub Apps → Edit → Advanced). Delete its key from the Keychain:
   `security delete-generic-password -a <keychain-account> -s <keychain-item>`, with the values from item 1
5. Delete what belongs to this installation alone (item 1), each by its whole path: the three folders, the file, the link and the tool folder. When you had chosen a folder that also has other files in it, delete only
   those of needs-human. The state folder also has the notes of `nhctl setup` and copies of your global instructions from before each change (`setup/backup`).
6. The issue repository and the board hold your decisions. Keep them, archive the repository, or delete both on GitHub. The instance folder is only a checkout of the repository. Before you delete it, look
   for files and commits that are only there: `git status --ignored` (the files in `tmp/` are ignored) and `git log --branches --not --remotes`.
