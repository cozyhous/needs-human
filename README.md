![A terminal in which an AI coding agent asks how to handle the stale-epoch case of an A-1 specification. It offers four options and explains none of them.](docs/images/banner.png)

# needs-human

A place where your coding agents ask you for decisions: one private GitHub repository for questions, approvals and work requests from all your projects.

**It runs on macOS only.** You can use it with or without [Orca](https://orca.dev): with Orca, an operator bot takes your answer back to the agent that asked. Without it, you tell the agent yourself that you have answered.

[Korean](README.ko.md)

## Why this exists

When you hand work to a coding agent such as Codex or Claude, it stops now and then to ask you for a decision. Both the explanation and the question tend to be very short, and they lean on context that only the agent has. The question in the picture above is one of these. To work out what you are being asked, you end up scrolling back through the session. When several sessions ask at once, it gets hard to keep track of which questions are still open, what you decided, and why. That is why this tool exists.

Agents write up the decisions they need from you as GitHub issues, with the background, the options, and a recommendation with its reasoning. You read and answer them in one place, your answers stay on record, and with Orca an operator bot passes each one back to the agent that asked.

## How it goes

1. An agent needs a decision. It files an issue with the background, the options and its recommendation, and asks you.
2. The question is on your board, in the view Needs me, together with those of your other projects.
3. You answer in your own words, in a comment or in the session of the agent. You run no command and do not close the issue.
4. Your answer is recorded on the issue, which closes as Decided, and the agent goes on. When you answered in a comment, the operator bot records it and tells the agent. [Without Orca](docs/manual/en/setup.md#without-orca), you tell the agent, and it records your comment.

[![A GitHub Projects board called Needs Human with the view Needs me open. Its table lists three decisions and one approval that wait for a person, with their priority, kind, project and status.](docs/images/board-example.png)](docs/images/board-example.png)

*An example of the view Needs me with made-up projects and issues: the decisions and approvals that wait for a person. Click it to see it in full size.*

[An example with the commands](docs/manual/en/how-it-works.md#an-example-with-the-commands) shows each step. The same page says what happens [when an answer cannot be delivered](docs/manual/en/how-it-works.md#when-an-answer-cannot-be-delivered).

## What it does

- **One list of open questions.** The board shows what waits for you, how urgent it is and what it blocks. When you have not answered an agent in its session for 30 minutes, its rules tell it to file the question.
- **Answers that stay on record.** The issue keeps your own words, the time and what follows from them. When you change your mind, the latest answer counts.
- **Decisions stay yours.** Agents write with the command line tool `nhctl`, which settles a decision only with your answer. [What it can check, and what not](docs/manual/en/how-it-works.md#what-you-can-rely-on).
- **Merging is up to you.** The proposed rules let an agent merge its own pull request once you have approved exactly this merge and the checks have passed. You can keep merging to yourself.
- **Work requests.** You can hand out work with an issue too. Progress and result come back to the same issue.
- **English or Korean** in the issues and the issue forms. The tool itself speaks English.

## Is it for you?

You need:

- a Mac. The key of the GitHub App is kept in the macOS Keychain, so Linux does not work, also not in a container on a Mac
- Python 3.11 or newer, the Command Line Tools of Xcode, and git with your name and email address
- [GitHub CLI](https://cli.github.com) with your login and the scopes `repo` and `project` (`gh auth refresh -s project` adds the second one). GitHub Free is enough
- Orca on one Mac, only if answers are to be delivered automatically. Without it you [do some things yourself](docs/manual/en/setup.md#without-orca)

The installation makes a private repository for the issues, a board and a GitHub App of your own. Know this before you decide:

- **Every registered agent can read all issues** in this repository. So use it only for projects that may see each other's questions.
- **With Orca, the text of issues and comments goes through Orca Cloud,** which can keep it for up to 7 days. It also stays in the folder of the bot on your Mac. Orca and the models of your agents have their own terms and prices.
- **An answer in a session cannot be checked.** For a comment, `nhctl` checks that your account wrote it. For a session, it relies on the agent quoting you correctly.
- **It uses your `gh` login** for the installation, the board and the operator bot. Other programs of your macOS user can use this login too, and can read the key of the App in the Keychain.
- **It adds one section to the global instructions of your agents,** which the agents of all your projects read.
- **Updates:** with an operator bot, the hourly check updates the tool folder by itself to the newest version on the branch `release`. You can [turn this off](docs/manual/en/operations.md#updating): then the bot tells you about a new version and updates when you say so. Without a bot, you run `nhctl self-update` yourself.

## Installation

Get the tool. `<tool-dir>` is the absolute path of a new folder that is not inside another repository, such as `/Users/alice/work/needs-human`. Write your path instead of `<tool-dir>` in the command and in the text for the agent:

```bash
gh repo clone cozyhous/needs-human <tool-dir> -- --branch release
```

Next, choose the session of your coding agent. An ordinary session on this Mac is best, for example in a terminal. The Home Chat of an Orca bot works too, from the beginning to the end, but do not use another chat of a bot ([why](docs/manual/en/install.md#in-which-session)).

Then tell the agent:

```text
Help me install needs-human. The tool is in <tool-dir>. Read skills/needs-human-setup/SKILL.md there and follow it.
Begin with the talk: what it changes, what I have to decide, and what you recommend. Change nothing before I agree.
```

The agent goes through the choices with you first, for example with or without an operator bot. Then it shows what each step would change and waits for your yes. Some things only you can do, such as creating the GitHub App.

You can also do it yourself:

- **With the commands:** read what you need and what to decide in [the installation manual](docs/manual/en/install.md), and go on with [its step 1](docs/manual/en/install.md#1-nhctl). You have the clone already.
- **By hand:** [the setup manual](docs/manual/en/setup.md) has every step with its reasons and a check. In its step 2, leave out the clone, run `<tool-dir>/install.sh`, and go on with the issue repository.

`install.sh` never replaces an `nhctl` that is already there: [another program has the same name](docs/manual/en/setup.md#5-installing-nhctl).

## Documents

| Document | Read it when you want to |
| --- | --- |
| [Installation](docs/manual/en/install.md) | install with `install.sh` and `nhctl setup`, change something later, or know why a step stops |
| [Setup by hand](docs/manual/en/setup.md) | do a step yourself, know the reason for a value, or use it without Orca |
| [How it works](docs/manual/en/how-it-works.md) | see an example with the commands, and know what you can rely on and what happens when an answer does not arrive |
| [Watches](docs/manual/en/watches.md) | know what the hourly check looks for, or turn on the optional checks |
| [Operations](docs/manual/en/operations.md) | update, add a project, solve a problem, or remove it again |
| [Commands](docs/manual/en/commands.md) | look up what a command of `nhctl` does and why it refuses something |
| [Design](docs/design.md) | know the rules for issues, labels, the board, records and bots, with the reasons |
| [Contributing](CONTRIBUTING.md) and [development](docs/development.md) | report a problem, or change the tool and run its tests |

## License

[MIT](LICENSE)
