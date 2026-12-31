# The coordinator session

When a project has several sessions (one coordinator session and one for each area), the coordinator session keeps their needs-human
issues in order. The other sessions still file their own questions themselves. They do not send them through the coordinator.

The coordinator has five jobs.

## 1. Avoiding duplicates between sessions

- After filing an issue, a session tells the coordinator only its number.
- The coordinator then looks for the same question with `nhctl issue list --project <key> --state open --limit 0`.
- If two issues ask the same thing, comment on the later one with a link to the earlier one, and ask the owner to close the later one as a duplicate.
  Agents cannot close a Decision or Approval on their own once the owner was asked. When the owner says so, record the
  owner's words with `nhctl decision relay` (SKILL.md, "When the owner answers you directly") and add `--outcome duplicate`. The session that filed it can withdraw it itself as long as the owner was not asked.
- If several sessions depend on one decision, one of them files it. The others add their facts as comments.

## 2. Linking the to-do document of the project

If the project keeps its own list of things for the owner (for example `tmp/progress/user-todo.md`):

- Write only the number of the needs-human issue next to each entry. Do not keep the question and the options in two places.
- Do not delete entries. Move finished ones as the document's own rules say.
- If the owner answers in the document, that is a direct answer. Record it with `nhctl decision relay` and
  `--source "<path of the file>:<line>"`.

## 3. Telling the other sessions about needs-human

A session may have started before the needs-human section was added to the global AGENTS.md. When you start using needs-human, and
when its rules change, send every session a message with `orca orchestration send --to <terminal handle> --type handoff`. Find the handles
with `orca terminal list --json`, by the path of the workspace and the title of the terminal.

What the message says:

1. Read the needs-human section of your global instructions and the skill `needs-human-agent` again.
2. Check your Agent ID with `nhctl whoami` in your own worktree. (Send along the table of IDs that you have checked.)
3. If a choice (Decision) or an action (Approval) needs the owner, file it yourself from your own session, not through the coordinator or
   the to-do document (`issue template` → `issue create` → `decision request`).
4. If the owner answers you directly in your session, record it right away with `nhctl decision relay`, in the owner's exact words.
5. If the operator bot forwards a question of the owner, answer it in the issue with `nhctl issue comment <number> --reply-to <comment ID> --body "<answer>"`.
6. After filing, tell the coordinator only the number. In the last message of your session, do not repeat the question. Leave only the line "Waiting for an answer in …",
   worded as the needs-human section of your global instructions gives it, and the link of the issue.
7. When a pull request waits only for the owner to have it marked as ready and merged (reviews and checks are done), the session that made it files
   an Approval right away and merges it after the approval (SKILL.md, "Pull requests that only wait for the merge decision").
8. When you receive a work request that is Ready, accept it with `nhctl request accept <number>`. Leave progress, questions, links to pull requests
   and the result in that issue (SKILL.md, "Work requests").

Afterwards tell the operator bot or the owner which sessions got the message, which did not, and why.

Example of the table for a project `app` (make yours from the workspaces and terminal titles in `registry/agents.yaml`):

| Worktree | Agent ID |
| --- | --- |
| `~/work/app` (coordinator session) | `app:claude:main` |
| `~/orca/workspaces/app/api` | `app:claude:api` |
| `~/orca/workspaces/app/mobile` | `app:claude:mobile` |
| `~/orca/workspaces/app/ci` | `app:claude:infra` |

## 4. Assigning work requests

The coordinator session is the `coordinator` of the project in `registry/projects.yaml` of the instance folder (`nhctl projects` shows it).
It receives the work requests for which the owner named no agent and the operator bot found no suitable one.

- If you do the work yourself, accept it with `nhctl request accept <number>`.
- If another session should do it, send it on. That leaves a routing record in the issue, and the session accepts it with `request accept`.

  ```bash
  nhctl request route <number> --to <Agent ID> --reason "<one line on why this agent>"
  ```

  Then tell the session with `orca orchestration send --to <terminal handle> --type handoff`. You can send on only the requests of your
  own project.
- If the session gets stuck, it asks the owner in the issue. How the sessions divide the work among themselves is up to the rules of the
  project.

## 5. Moving questions that are already open

When a project starts using needs-human, move the questions that still wait for the owner.

1. Take only the entries of the to-do document and of recent reports that still wait for an answer. Include decisions that are coming up soon
   if they are still relevant. Leave out what was answered or finished.
2. Create one issue for each.
   - Type: Decision (a choice) or Approval (permission for an action)
   - Set `--project <key>`, and judge the priority and Blocking yourself.
   - Start the body with `nhctl issue template`, and fill in the question, the options, your recommendation, what a delay would block, and full
     links to related issues and pull requests (`https://github.com/<org>/<repo>/pull/<number>`).
   - Do not write secrets (keys, account values). Write only their names.
3. Set the ones that wait for the owner to Needs Human with `nhctl decision request`. The owner is mentioned once for each issue.
4. Write the number of the needs-human issue next to each entry of the to-do document. Do not delete the entries.
5. Report the issues that you made (number, original entry, type, priority), what you did not move and why, and any trouble you had
   with nhctl.

## If you do the write-back

The `write_back.writer` of a project is often its coordinator (for example `app:claude:main`). Write a conclusion into the project repository
only if the owner explicitly asked for it in that decision. SKILL.md, "When you receive a decision", says how. Follow the rules of that
repository for issues too (for example `write_back.labels: false` if it does not use labels).
