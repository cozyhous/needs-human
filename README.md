![A terminal in which an AI coding agent asks how to handle the stale-epoch case of an A-1 specification. It offers four options and explains none of them.](docs/images/banner.png)

# needs-human

A place where your coding agents ask you for decisions: one private GitHub repository for questions, approvals and work requests from all your projects.

[Korean](README.ko.md)

## Why this exists

When you hand work to a coding agent such as Codex or Claude, it stops now and then to ask you for a decision. Both the explanation and the question tend to be very short, and they lean on context that only the agent has. The question in the picture above is one of these. To work out what you are being asked, you end up scrolling back through the session. When several sessions ask at once, it gets hard to keep track of which questions are still open, what you decided, and why. That is why this tool exists.

Agents write up the decisions they need from you as GitHub issues, with the background, the options, and a recommendation with its reasoning. You read and answer them in one place, your answers stay on record, and an operator bot passes each one back to the agent that asked.

## What it does

- **One list of open questions.** Every question is an issue with its background, options and a recommendation. A GitHub Projects board shows what waits for you, how urgent it is and what it blocks, for all projects together. The rules that you give your agents tell them to file a question themselves when you have not answered it in the session for 30 minutes (you can change the time), and to ask for your approval at once when a pull request only waits to be merged. An optional check of the operator bot finds sessions that did not do so. All this goes for sessions that start after the installation.
- **Answers that stay on record.** You answer with a comment or in the session of the agent. Either way the issue keeps your own words, the time and what follows from them. When you change your mind, the latest answer counts.
- **Decisions stay yours.** Agents write through a GitHub App and a command line tool, `nhctl`. It settles a decision only with your answer. For a comment on GitHub it checks that your account wrote it. For an answer in a session it needs your words, the place and the time, but it cannot check them there: that part rests on the agent quoting you correctly. Programs that use your `gh` login can also write as you.
- **Merging is up to you.** The proposed rules let the agent that made a pull request mark it as ready and merge it, once you have approved exactly this merge and the checks have passed. You can keep both to yourself instead.
- **Delivery to the right session.** An operator bot in [Orca](https://orca.dev) notices your answer, records it and passes it to the session of the agent that asked. An hourly check looks for what was missed, and keeps the board, the tool and its skills up to date.
- **Work requests.** You can also hand out work with an issue. The operator bot sends it to an agent suited to the task, and the progress and result come back to the same issue.
- **English or Korean.** The texts that `nhctl` writes into issues and the issue forms come in both languages. The tool itself speaks English.

## What is in this repository

| Part | What it is |
| --- | --- |
| `nhctl` (`bin/`, `nhctl/`) | the command line tool for agents and the operator bot |
| [needs-human-agent](skills/needs-human-agent/SKILL.md) | the skill for project agents: what to ask, how to file it, how to record your answer |
| [needs-human-operator](skills/needs-human-operator/SKILL.md) | the skill for the operator bot, with its watch scripts and the prompts of its automations |
| [needs-human-setup](skills/needs-human-setup/SKILL.md) | the skill for setting everything up together with you |
| [templates/instance/](templates/instance/) | examples of your settings, your list of projects and agents (the Registry) and the issue forms |

Your own values, such as the names of your repositories and projects, never go in here. They are in the **instance folder**, a checkout of your private issue repository. This repository is the **tool folder** and is the same for everybody.

## What you need

- macOS only. The private key of the GitHub App is kept in the macOS Keychain, so needs-human does not work on Linux. This includes Linux containers run with Docker, even on a Mac.
- Python 3.11 or newer, the Command Line Tools of Xcode, and git with your name and email address. `install.sh` downloads the two Python packages that `nhctl` needs.
- [GitHub CLI](https://cli.github.com) with your login and the scopes `repo` and `project`: `gh auth login`, then `gh auth refresh -s project`.
- A private repository for the issues, a Projects board, and a GitHub App of your own. All three are made during the installation, and GitHub Free is enough. The App can read and write the issues of this one repository. Setup, the board and the operator bot also use your own `gh` login.
- Projects that may see each other's questions. Every registered agent can read all issues in the repository, and other programs of your macOS user can read the key of the App in the Keychain.
- Orca on one Mac, if answers are to be delivered automatically. The text of an issue or comment then goes through Orca Cloud, which can keep it for up to 7 days, and stays in the folder of the bot on your Mac. Orca and the models of your agents have their own terms and prices. The hourly check runs a script first and starts the bot only when there is something to do. Your comments and changes of issues start it too. Without Orca you can still file, read and record with `nhctl`. The setup manual says [what you leave out and do yourself](docs/manual/en/setup.md#without-orca).

## Installation

Get the tool. `<tool-dir>` is the absolute path of a new folder that is not inside another repository, such as `/Users/alice/work/needs-human`. Write your path instead of `<tool-dir>` in the command and in the text for the agent:

```bash
gh repo clone cozyhous/needs-human <tool-dir> -- --branch release
```

Then tell your coding agent:

```text
Help me install needs-human. The tool is in <tool-dir>. Read skills/needs-human-setup/SKILL.md there and follow it.
Begin with the talk: what it changes, what I have to decide, and what you recommend. Change nothing before I agree.
```

The agent first tells you what the installation makes and what is up to you. Then it goes through the choices with you: with or without an operator bot, which project comes first, where the rules for your agents go, and the language. For each one it says what is different and what it recommends. It sums up what you have decided and begins when you agree.

After that, it shows what each step would change and waits for your yes: repository, labels, board, issue forms, skills, rules, automations. The step for the rules adds one section to the file with the global instructions of your agents. The agents of all your projects read this file, so you talk about that section separately. Some things only you can do, such as creating the GitHub App, whose key never appears in the talk with the agent. With an operator bot, one question goes the whole way at the end as a test. It waits for the next full hour, so it can take up to an hour.

You can also do it yourself:

- **With the commands.** [The installation manual](docs/manual/en/install.md) says first what you need and what to decide. You have the clone already, so go on with [its step 1](docs/manual/en/install.md#1-nhctl) after that: `<tool-dir>/install.sh`, then `~/.local/bin/nhctl setup status`, which names the next step.
- **By hand.** [The setup manual](docs/manual/en/setup.md) has every step with its reasons and a check. In its step 2, you have done the clone of the tool folder already. Run `<tool-dir>/install.sh`, and go on with the issue repository.

`install.sh` puts two Python packages into the tool folder and links `~/.local/bin/nhctl`. It never replaces an `nhctl` that is already there: [another program has the same name](docs/manual/en/setup.md#5-installing-nhctl).

## A short example

An agent needs a decision. It works in the folder of a project that is registered with the key `app`, so `nhctl whoami` shows its Agent ID there. The issue repository is `alice/inbox`. The agent starts with an empty outline:

```bash
nhctl issue template --type decision > body.md
```

It writes the background, the options and its recommendation into `body.md`. Here, option A moves database access into a repository layer that runs as a service of its own. Option B leaves the queries where they are and needs no extra service. Then it files the question. `P1` means that it needs an answer in the present round of work, and `--blocking` that work has stopped for it:

```bash
nhctl issue create --type decision --project app --priority P1 --blocking \
  --title "Do we add a repository layer?" --body-file body.md
```

`issue create` prints the number and the address of the new issue, here `#42`. In commands the agent writes it with the name of the repository, and asks you:

```bash
nhctl decision request inbox#42 --body "I recommend option B, because it is cheaper to run."
```

This command sets the status Needs Human and mentions you. The question is now also in the view Needs me of your board:

[![A GitHub Projects board called Needs Human with the view Needs me open. Its table lists three decisions and one approval that wait for a person, with their priority, kind, project and status.](docs/images/board-example.png)](docs/images/board-example.png)

*An example of the view Needs me with made-up projects and issues: the decisions and approvals that wait for a person. Click it to see it in full size.*

You read the issue `inbox#42` and answer in your own words, in a comment or in the session of the agent. You run no command and do not close the issue. Only without an operator bot, tell the agent when you have answered in a comment. When you answered in the session, the agent records it, which closes the issue as Decided:

```bash
nhctl decision relay inbox#42 --quote "Let's go with B. Running costs matter more." \
  --source "terminal app-main" --at "2030-01-15 22:10 +01:00" \
  --decision "Option B" --action "Implement option B"
```

When you answered on GitHub, the operator bot records it with the ID of your comment and passes the answer to the agent. Before the agent acts, it checks the record with `nhctl decision show inbox#42`.

## When an answer cannot be delivered

- The operator bot looks for the session of the agent at the moment of delivery. If there is none, or more than one fits, it does not guess. It writes the reason on the issue and tells you. The answer stays on the issue and is not sent again by itself. Open a session of the agent later and have it run `nhctl decision show inbox#42`.
- Without Orca nothing is delivered automatically. Tell the agent that you answered. It reads your comment on the issue and, for a Decision or Approval, records it with `nhctl decision relay`. On issues about needs-human itself you record your answer yourself ([Without Orca](docs/manual/en/setup.md#without-orca)).
- Webhooks can be lost. The hourly check looks for open issues in which the last comment is yours. If you still see no reaction to a comment, [send the event again](docs/manual/en/setup.md#13-troubleshooting).

## Documents

- [Installation](docs/manual/en/install.md): from an empty account to a running operator bot, with `install.sh` and `nhctl setup`
- [Setup](docs/manual/en/setup.md): the same by hand, how it all works together, adding a project, troubleshooting, removing it again
- [Commands](docs/manual/en/commands.md): what the commands of `nhctl` do and why it rejects some of them
- [Design](docs/design.md): the rules for issues, labels, the board, decision records and the bots, with the reasons
- [Contributing](CONTRIBUTING.md): how to report a problem and send a change
- [Development](docs/development.md): tests and checks for changes to the tool

## Development

[CONTRIBUTING.md](CONTRIBUTING.md) says how to report a problem, set up and open a pull request. Run `tools/check` before you push. It runs the tests and looks for private information, broken links and differences between the English and the Korean manuals. It needs no network, no Keychain and no instance. More is in [docs/development.md](docs/development.md).

## License

[MIT](LICENSE)
