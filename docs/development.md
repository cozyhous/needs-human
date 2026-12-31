# Working on needs-human

For people and agents who change the tool itself. How to set up and send a change is in [CONTRIBUTING.md](../CONTRIBUTING.md). The design is in [design.md](design.md).

## Checks

```bash
tools/check
python3 -B -m unittest tests.test_refs
```

The first command checks everything. Run it before you push and before you merge. The second one runs a single test module.

`tools/check` needs no network, no Keychain and no instance. It does the following:

- **Private information.** `tools/check_private.py` looks through the files. If it finds something, the other checks do not run, because their output could show it.
- **Tests**, on Python 3.11 (the oldest supported version) and on the newest version installed.
- **Python 3.9.** Scripts that run with the Python of macOS compile with it.
- **Links** between the documents (`tools/check_links.py`).
- **Manuals.** `tools/check_manuals.py` compares the Korean manuals with the English ones ([Languages](#languages)).

Everything after the first check runs in a new copy of the files, without those that git ignores. So nothing passes because of a file or an old `__pycache__` that exists only on your computer. Environment variables of Python such as `PYTHONPATH` and
packages installed with `pip install --user` are not used either. A link that leads out of the repository is an error and is not followed.

If you have only one version of Python, or no macOS, use `tools/check --available-python`. Versions and tests that could not run are listed as `NOT CHECKED`. Without the option that is a failure.

When everything has passed and the copy is exactly the tree of the commit, the hash of that tree is recorded in the git folder. Differences that git hides, such as `skip-worktree`, are noticed too. When anything was `NOT CHECKED`, nothing is recorded.

## Tests and your own instance

The tests are cut off from the real settings of your computer. On macOS, they and all programs that they start run in a sandbox:

- In your home folder they can read only this checkout and Python. Your instance, and the state and `gh` folders named by environment variables, can be neither read nor written, wherever they are.
- They cannot run `gh`, `orca` or `security`, and cannot connect to another computer.
- If this checkout or the temporary folder (`TMPDIR`) is one of those folders or lies inside one, `tools/check` does not make a copy, and tests that you run directly stop before the first one. Tests that you run directly check the search path of Python
  in the same way. If such a folder lies in this checkout and has files that git does not ignore, `tools/check` stops before it reads them.

The rules are in `tests/__init__.py` and `tools/own_folders.py`.

## Private information

This repository is meant for everybody, so no name of an instance, a project, a company or a person may get into a file, a commit or a tag. `tools/check_private.py` looks for home paths, e-mail addresses, identifiers, credentials and Korean text in the
wrong place. Names that only you know go into a word list in your instance folder, `config/instance-words.txt`. The head of the script explains the format.

- It prints the place and the rule, never the text that it found. A private part of a file or branch name is shown as `***`.
- `tools/check_private.py --text <file>` checks a text before you publish it, such as the body of a pull request.

The hook `tools/hooks/pre-push` checks every commit that the remote does not have, and refuses

- private information, or a missing word list
- a tree that has not passed `tools/check`
- an author, committer or tagger who is not allowed here. There are two ways to be allowed:
  - `user.name` and `user.email` of git on this computer, when that is a noreply address of GitHub
  - an identity that is listed as a whole, with any address: `git config --add needs-human.identity "Name <e-mail>"`. List another address only when it may be public, because everybody can read it in the commit

When your word list has a word for a listed identity, the list needs an `allow:` line for exactly that identity too. In files, file names and messages the address stays a finding.

The head of the hook explains how to install it.

## Languages

English is the language of this repository: code, comments, messages, tests, skills, prompts and documents. Korean is allowed only where it is the point:

- `nhctl/text/ko.py` and `skills/needs-human-operator/scripts/nh_text_ko.py`: Korean texts for issues, and the patterns that read them
- `templates/instance/issue-forms/ko/`: Korean issue forms
- `tests/korean/`: tests for them
- `README.ko.md` and `docs/manual/ko/`: Korean manuals

The list is `KOREAN_FILES` in `tools/check_private.py`. Korean text anywhere else is a finding.

**Texts in issues.** Each language is one object of the same class (`nhctl/text/texts.py`), so a text that is missing in one language stops the import. nhctl writes in the language of the setting `language` and reads all of them. When you change a text that nhctl
or a prompt looks for later, keep the old form readable: closed issues still have it.

**Manuals.** The English files are the originals: `README.md` and `docs/manual/en/`. The first line of a Korean file names its original and the SHA-256 of the version that was translated. When you change an English manual:

1. Change the Korean one in the same way, if you can. Headings, paragraphs, lists, tables and code blocks have to match one by one. In code blocks only comments, placeholders and texts that people read (such as the value of `--title`) are translated.
   A text with a variable or a command of the shell in it (`"exit code $?"`) stays in English.
   Use only the simple Markdown that `tools/check_manuals.py --help` lists. The check reports everything else, because it cannot compare it.
   A diagram begins with ` ```text diagram ` and is translated line by line. Its commands, options and file names stand in backticks and stay the same.
2. Run `tools/check_manuals.py --update docs/manual/ko/setup.md` with the Korean files that you changed, to write the new hash into them. Do that only after their content has been brought in line. If the check also warns about another manual, leave that warning.

If you do not know Korean, leave the file as it is. The check only warns about it. But when you move, rename or delete an English manual, do the same with the Korean one and correct the path in its first line: a Korean
file without its original makes `tools/check` fail. For a release, `tools/check_manuals.py --strict` has to pass.
