# Contributing to needs-human

Reports, questions and pull requests are welcome, in English. This page says how to begin. [docs/development.md](docs/development.md) explains the checks and the rules in full, and [docs/design.md](docs/design.md) why the tool works as it does.

## Reporting a problem

Open an issue in this repository. Say what you ran, what you expected and what happened, with the version of macOS and the output of `git rev-parse --short HEAD` in the tool folder. For the installation, add what `nhctl setup status <step>` prints for the step that stopped.

Read the output before you post it. It can have the names of your repositories, projects and bots, and the paths of your home folder. Replace them, and leave out keys, tokens and the webhook URL.

When you want to change how the tool works, and not only correct a mistake, open an issue first. Then we can agree on the way before you write the code.

## Setting up

You need neither an installation of needs-human nor Orca, a GitHub App or a key to work on the code.

1. Fork the repository and clone your fork. Use another folder than the tool folder of your own installation: `nhctl` runs from that one, and it is updated by itself.
2. Install Python 3.11 and the newest Python, and give both the packages `cryptography` and `PyYAML`. The tests do not use packages that were installed with `pip install --user`. With Homebrew's Python, make an environment for each version and put both in front of `PATH`:

   ```bash
   for version in 3.11 <newest version>; do
     python$version -m venv <folder for environments>/$version &&
       <folder for environments>/$version/bin/pip install cryptography PyYAML
   done
   export PATH="<folder for environments>/3.11/bin:<folder for environments>/<newest version>/bin:$PATH"
   ```

3. Make a branch from `main`, and commit your change.
4. Run `tools/check`. With one version of Python, or without macOS, run `tools/check --available-python`, and say in the pull request what it lists as `NOT CHECKED`. The tests also need `/bin/bash` and `/bin/zsh`. macOS has both. On Linux, install zsh first.

[Checks](docs/development.md#checks) says what the command looks at, and how to run a single test.

## What a change needs

- **Tests** for what it does. They run without a network, a Keychain and an instance.
- **English** in code, comments, messages, documents and commits. The few places for Korean are listed under [Languages](docs/development.md#languages). When you change `README.md` or a page in `docs/manual/en/`, change the Korean page too if you can. If you do not know Korean, leave it: the check only warns, and we bring it in line.
- **No private information:** no real names of people, companies, projects, bots or repositories, no home paths and no e-mail addresses, also not in commit messages and branch names. Use made-up names such as `alice/inbox` and `app`. `tools/check` finds many of these, but it cannot know your own names. You can list them in a file outside of the repository and name that file with `CHECK_PRIVATE_WORDS`. Without a list, the check says that it skipped this part, which is fine for a contribution. More is under
  [Private information](docs/development.md#private-information).
- **No lines that credit an AI tool** in commits, files or the pull request. The check refuses them. You may use such tools, and you answer for the result.

Your name and e-mail address in the commits will be public. GitHub can give you a [noreply address](https://docs.github.com/en/account-and-profile/reference/email-addresses-reference) for this. You do not need the pre-push hook. It is for maintainers.

## Opening a pull request

- Open it against `main`. `release` is the branch that installations follow, and maintainers move it.
- One pull request is for one purpose. Say what was wrong or missing, what is different now, and how you checked it.
- When something changes for installations that are there already, such as a setting, a prompt or a form, say what their owners have to do.
- Before you publish the text, you can check it: `tools/check_private.py --text <file>`.

By contributing you agree that your work is published under the [MIT license](LICENSE) of this repository.
