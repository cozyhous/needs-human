# The hourly check and the watches

What the regular checks of the operator bot look for, where they leave their results, and how to turn on the optional ones. The hourly check itself is made in [step 10 of setup.md](setup.md#10-the-hourly-check-and-the-watches) or by `nhctl setup`.
None of this applies without an operator bot. All pages are in [the list of documents](../../../README.md#documents).

The placeholders (`<...>`) are explained in [setup.md](setup.md#placeholders-and-settings). Run `orca automations create` in your own terminal, in an ordinary session or in the Home Chat of the bot, not in another chat of the bot ([why](install.md#in-which-session)).

Before you follow the commands on this page, set these two in the shell that runs them, and again in every new one. An agent may use a new shell for every call: then these lines stand in the same call, above the command, each on a line of its own. Without `$S`, an automation is made with a wrong path, and its check never runs.

```bash
T=<tool-dir>/skills/needs-human-operator/templates
S=$HOME/.agents/skills/needs-human-operator/scripts
mkdir -p <instance-dir>/tmp     # for the prompts
```

## The watches and their results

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
- The `question` watch reads all comments of the open issues at each check. It follows only what was marked with `issue comment --forwarded-to`. Older
  questions that were forwarded without that mark are not followed.
- A check writes its result before it saves its state. If it is stopped in between, the next check reports the same changes again.
- To run failed watches again by hand, give `--name retry` and only their names.
- `<watch-dir>/last-run-<watch>.json` shows when a watch last ended, its exit code and how long it took.

## What the hourly check does

What `nh-hourly-precheck.sh` does:

1. `nhctl self-update --automatic --json`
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
   - With `update.automatic: false`, there is a new version of the tool that the owner has not heard of (`nh_hourly_attention.py --new-version`). The bot tells the owner, and marks the version with `--told <commit>` in the next run, when it sees that the
     message is there. After that, the check does not wake it for the same version ([operations.md](operations.md#automatic-updates-of-the-tool)).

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

## Sessions that wait for an answer (optional)

When a project agent asks the owner something in its session and waits for a long time, this watch has the question filed as an issue. The Registry decides what is
watched: for each project of an agent with a registered workspace, every workspace of the repository named in `orca.repo`. Without
`orca.repo`, only the registered folders and what is below them. It uses the same time as the rule in the global instructions ([step 7 of setup.md](setup.md#7-rules-for-the-agents)).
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

## Changes of project issues (optional)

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

## New issues (optional)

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

- It can only see repositories in which the GitHub app of Orca is installed ([step 8 of setup.md](setup.md#8-connecting-orca)). One automation covers the repositories of several projects. Leave out
  repositories that are registered as upstreams.
- Issues opened with the owner's account do not start an event. Agent sessions open many issues with that account, so the prompt does not hand over such
  issues either.
- Always give `--runs-in chat --results-to chat`. Without them, an automation that starts from an event may answer with a comment on the GitHub issue.
- If you use `pr`, turn on the watch for changes of project issues above as well. An issue that was handed over is added to it, so that the session hears about
  new requirements and comments.
- The procedure, and which issues are not handed over (closed, duplicate, already in progress, assigned to someone else), are in
  `references/new-issues.md` of the skill `needs-human-operator`.

## Fixes in upstream repositories (optional)

When a project waits for a fix in another repository, this has the waiting work continued as soon as the fix is there. The repositories are listed
under `upstreams` in `registry/projects.yaml` (["Adding a project"](operations.md#adding-a-project)).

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
