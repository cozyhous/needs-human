"""install.sh: the Python environment in the tool folder and the link ~/.local/bin/nhctl.

The tests use a copy of the script in a temporary repository. The Pythons are fakes that note every call and make an environment
without any download, and nhctl is a fake too.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - prepares the test environment before nhctl is imported

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin")

# It tells the questions of the script apart by a word in the code. STOP_AT names a command at which the script is killed.
FAKE_PYTHON = """#!/bin/sh
printf '%s\\n' "$0 $1 $2" >>"{calls}"
here=$(dirname "$0")
case "$1 $2" in
  "-c "*ensurepip*) [ {minor} -ge 11 ] ;;
  "-c "*yaml*) [ -f "$here/../packages" ] ;;
  "-m venv")
    [ "${{STOP_AT:-}}" != venv ] || kill -9 "$PPID"
    mkdir -p "$3/bin" && cat "$0" >"$3/bin/python3" && chmod +x "$3/bin/python3"
    [ "${{STOP_AT:-}}" != pip ] || kill -9 "$PPID"
    ;;
  "-m pip")
    [ -z "${{NO_NETWORK:-}}" ] || {{ echo "no network" >&2; exit 1; }}
    [ -n "${{BAD_PACKAGES:-}}" ] || touch "$here/../packages"
    ;;
  *) exit 64 ;;
esac
"""

OTHER = '#!/bin/sh\necho called >>"$HOME/called"\n'


def script(path: Path, text: str = OTHER) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return path


class InstallCase(unittest.TestCase):
    def setUp(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.home, self.tool, self.calls = self.base / "home", self.base / "a tool's folder", self.base / "calls"
        self.brew, self.intel, self.first, self.other = (self.base / name for name in ("brew", "intel", "first", "other"))
        for folder in (self.home, self.first, self.other):
            folder.mkdir()
        self.calls.touch()
        text = (ROOT / "install.sh").read_text(encoding="utf-8")
        for real, fake in zip(FOLDERS, (self.brew, self.intel)):
            self.assertIn(real, text)
            text = text.replace(real, str(fake))
        script(self.tool / "install.sh", text)
        script(self.tool / "bin" / "nhctl", '#!/bin/sh\necho "nhctl 9.9 from $0"\n')
        self.git("init", "-q", "-b", "release")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "x")
        script(self.base / "stubs" / "xcode-select", "#!/bin/sh\nexit 0\n")
        self.python(self.brew / "python3")
        self.link, self.ours, self.venv = self.home / ".local/bin/nhctl", self.tool / "bin/nhctl", self.tool / ".venv"

    def git(self, *arguments: str) -> None:
        subprocess.run(["git", "-C", str(self.tool), *arguments], check=True, capture_output=True)

    def python(self, path: Path, minor: int = 15) -> Path:
        return script(path, FAKE_PYTHON.format(calls=self.calls, minor=minor))

    def install(self, *arguments: str, path: str = "", command: str = "", **env: str) -> subprocess.CompletedProcess:
        self.calls.write_text("", encoding="utf-8")
        return subprocess.run(
            [command or str(self.tool / "install.sh"), *arguments], capture_output=True, text=True, timeout=60, cwd=self.base,
            env={"HOME": str(self.home), "PATH": path or f"{self.first}:{self.home}/.local/bin:{self.other}:{self.base}/stubs:/usr/bin:/bin", **env},
        )

    def snapshot(self) -> dict:
        found = {}
        for path in sorted([*self.home.rglob("*"), *self.venv.rglob("*"), self.venv]):
            if path.is_symlink():
                found[str(path)] = os.readlink(path)
            elif path.exists():
                found[str(path)] = path.read_bytes() if path.is_file() else None
        return found

    def assert_nothing_changed(self, before: dict, result: subprocess.CompletedProcess, *texts: str) -> None:
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertIn("Nothing was changed.", result.stderr)
        for text in texts:
            self.assertIn(text, result.stderr)

    def assert_installed(self, result: subprocess.CompletedProcess) -> None:
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(os.readlink(self.link), str(self.ours))
        self.assertTrue((self.venv / "needs-human.txt").is_file() and (self.venv / "packages").is_file())
        self.assertIn("nhctl 9.9 from ", result.stdout)
        self.assertFalse((self.home / "called").exists())


class InstallTest(InstallCase):
    def test_installs_and_can_be_run_again(self):
        self.assert_installed(self.install())
        before = self.snapshot()
        result = self.install()
        self.assert_installed(result)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(result.stdout.count("Unchanged: "), 2)
        self.assertNotIn("pip", self.calls.read_text(encoding="utf-8"))

    def test_dry_run_changes_nothing(self):
        before = self.snapshot()
        result = self.install("--dry-run")
        self.assertEqual((result.returncode, result.stdout.count("Would make: "), self.snapshot()), (0, 2, before))

    def test_says_when_the_folder_is_not_in_path(self):
        result = self.install(path=f"{self.base}/stubs:/usr/bin:/bin")
        self.assert_installed(result)
        self.assertIn('export PATH="$HOME/.local/bin:$PATH"', result.stdout)
        self.assertNotIn("export PATH", self.install().stdout)

    def test_called_through_a_link(self):
        (self.first / "setup").symlink_to("../a tool's folder/install.sh")
        self.assert_installed(self.install(command=str(self.first / "setup")))

    def test_wrong_arguments(self):
        for arguments in (("--force",), ("--python",), ("--python", "")):
            with self.subTest(arguments=arguments):
                self.assertEqual(self.install(*arguments).returncode, 2)
        self.assertEqual(self.install("--help").returncode, 0)
        self.assertEqual(self.snapshot(), {})


class LinkTest(InstallCase):
    """An nhctl that is there already is never replaced, and then nothing at all is changed."""

    def test_another_program(self):
        link, ours = self.link, self.ours
        copy = lambda: script(self.base / "copy" / "nhctl", ours.read_text(encoding="utf-8"))  # noqa: E731
        cases = {
            "file that cannot be run": lambda: link.write_text("x"),
            "program": lambda: script(link),
            "link to nothing": lambda: link.symlink_to(self.base / "gone"),
            "link to a folder": lambda: link.symlink_to(self.base),
            "link to a copy with the same content": lambda: link.symlink_to(copy()),
            "copy with the same content": lambda: shutil.copy(ours, link),
            "folder": lambda: link.mkdir(),
            "full folder": lambda: (link / "x").mkdir(parents=True),
            "in PATH": lambda: script(self.other / "nhctl"),
            "first in PATH": lambda: script(self.first / "nhctl"),
            "our link, and another program first in PATH": lambda: (link.symlink_to(ours), script(self.first / "nhctl")),
            "our link, and another program behind it": lambda: (link.symlink_to(ours), script(self.other / "nhctl")),
        }
        for name, make in cases.items():
            with self.subTest(name):
                link.parent.mkdir(parents=True)
                make()
                before = self.snapshot()
                place = self.first if "first" in name else self.other if "PATH" in name or "behind" in name else link.parent
                self.assert_nothing_changed(before, self.install(), "already there", str(place / "nhctl"))
                self.assertFalse((self.home / "called").exists())
                shutil.rmtree(self.home / ".local")
                for folder in (self.first, self.other):
                    (folder / "nhctl").unlink(missing_ok=True)

    def test_our_link(self):
        self.link.parent.mkdir(parents=True)
        for name, target in {"absolute": self.ours, "relative": Path("../../../a tool's folder/bin/nhctl"), "through another link": self.base / "hop"}.items():
            with self.subTest(name):
                (self.base / "hop").unlink(missing_ok=True)
                (self.base / "hop").symlink_to(self.ours)
                self.link.symlink_to(target)
                result = self.install()
                self.assertEqual((result.returncode, os.readlink(self.link)), (0, str(target)), result.stderr)
                self.link.unlink()

    def test_what_is_not_a_program_in_path_does_not_matter(self):
        (self.other / "nhctl").mkdir()
        (self.first / "nhctl").write_text("notes")
        self.assert_installed(self.install())
        # The same folder twice, under two names.
        (self.base / "again").symlink_to(self.link.parent)
        self.assert_installed(self.install(path=f"{self.base}/again:{self.link.parent}::{self.base}/stubs:/usr/bin:/bin"))


class PlaceTest(InstallCase):
    def test_command_line_tools(self):
        script(self.base / "stubs" / "xcode-select", "#!/bin/sh\nexit 2\n")
        self.assert_nothing_changed({}, self.install(), "xcode-select --install")

    def test_worktree(self):
        self.git("worktree", "add", "-q", str(self.base / "tree"))
        shutil.copy(self.tool / "install.sh", self.base / "tree")
        self.assert_nothing_changed({}, self.install(command=str(self.base / "tree" / "install.sh")), "is a worktree", str(self.tool))

    def test_folder_in_another_repository_or_in_none(self):
        shutil.rmtree(self.tool / ".git")
        self.assert_nothing_changed({}, self.install(), "is not a checkout of git")
        subprocess.run(["git", "init", "-q", str(self.base)], check=True)
        self.assert_nothing_changed({}, self.install(), "inside another git repository")
        self.assert_nothing_changed({}, self.install(GIT_DIR=str(self.base / ".git")), "inside another git repository")


class EnvironmentTest(InstallCase):
    def test_which_python(self):
        def made_with() -> str:
            result = self.install("--dry-run")
            return result.stdout.partition(" with ")[2].partition(", and")[0] or result.stderr

        self.python(self.intel / "python3", minor=14)
        self.python(self.other / "python3", minor=13)
        self.python(self.base / "shims" / "python3.12", minor=12)
        self.assertEqual(made_with(), str(self.brew / "python3"))
        (self.brew / "python3").unlink()
        self.assertEqual(made_with(), str(self.intel / "python3"))
        self.python(self.intel / "python3", minor=10)
        self.assertEqual(made_with(), str(self.other / "python3"))
        self.python(self.other / "python3", minor=10)
        (self.brew / "python3.13").symlink_to(self.base / "shims" / "python3.12")
        self.python(self.other / "python3.11", minor=11)
        self.python(self.other / "python3.14", minor=14)
        self.assertEqual(made_with(), str(self.other / "python3.14"))
        for name in ("python3.11", "python3.14"):
            (self.other / name).unlink()
        self.assert_nothing_changed({}, self.install(), "no Python 3.11 or later")

    def test_chosen_python(self):
        old, new = self.python(self.base / "old", minor=10), self.python(self.base / "new one", minor=12)
        self.assert_nothing_changed({}, self.install("--python", str(old)), "is not a Python 3.11 or later")
        self.assert_nothing_changed({}, self.install("--python", str(self.base / "gone")))
        self.assert_installed(self.install("--python", str(new)))
        self.assertIn(f"{new} -m venv", self.calls.read_text(encoding="utf-8"))
        # Naming one makes the environment again with it, also when the present one works.
        self.assert_installed(self.install("--python", str(self.brew / "python3")))
        self.assertIn(f"{self.brew / 'python3'} -m venv", self.calls.read_text(encoding="utf-8"))

    def test_environment_of_somebody_else(self):
        elsewhere = self.base / "elsewhere"
        script(elsewhere / "bin" / "python3")
        (elsewhere / "needs-human.txt").touch()
        cases = {"folder": lambda: script(self.venv / "bin" / "python3"), "file": lambda: self.venv.write_text("x"), "link": lambda: self.venv.symlink_to(elsewhere),
                 "link to nothing": lambda: self.venv.symlink_to(self.base / "gone"), "empty folder": self.venv.mkdir}
        for name, make in cases.items():
            with self.subTest(name):
                make()
                before = self.snapshot()
                self.assert_nothing_changed(before, self.install(), str(self.venv), *(["rmdir"] if name == "empty folder" else []))
                shutil.rmtree(self.venv) if self.venv.is_dir() and not self.venv.is_symlink() else self.venv.unlink()

    def test_first_block_of_the_manual(self):
        """docs/manual/en/install.md, step 1, in both shells. After an install.sh that stops, nothing that is called nhctl runs."""
        page = (ROOT / "docs" / "manual" / "en" / "install.md").read_text(encoding="utf-8")
        look, block = re.findall(r"(?ms)^```bash\n(.*?)^```$", page[page.index("\n## 1. nhctl"):page.index("\n## 2. ")])
        block = block.replace("<tool-dir>", shlex.quote(str(self.tool)))
        for shell in ("/bin/bash", "/bin/zsh"):
            for taken in (False, True):
                with self.subTest(shell=shell, taken=taken):
                    if taken:
                        script(self.link)
                    before = self.snapshot()
                    result = self.install("-c", block, command=shell)
                    if taken:
                        self.assert_nothing_changed(before, result, "nhctl")
                        self.assertFalse((self.home / "called").exists())
                        self.assertEqual(self.install("-c", look, command=shell).stdout.strip(), str(self.link))
                    else:
                        self.assert_installed(result)
                        self.assertEqual(result.stdout.count("nhctl 9.9 from"), 2, "once by the script, once by the line after it")
                    self.link.unlink()

    def test_file_that_only_has_the_name_of_the_mark(self):
        """The mark allows this script to empty the folder, so another file, or a link to a real mark, does not count."""
        self.assert_installed(self.install())
        real = self.base / "a real mark"
        shutil.copy(self.venv / "needs-human.txt", real)
        for name, make in {"empty": lambda mark: mark.touch(), "other words": lambda mark: mark.write_text("My notes about needs-human\n"), "link": lambda mark: mark.symlink_to(real)}.items():
            with self.subTest(name):
                shutil.rmtree(self.venv)
                script(self.venv / "bin" / "python3")
                make(self.venv / "needs-human.txt")
                before = self.snapshot()
                self.assert_nothing_changed(before, self.install(), str(self.venv), "did not make it")

    def test_goes_on_after_a_stop(self):
        for env in ({"STOP_AT": "venv"}, {"STOP_AT": "pip"}, {"NO_NETWORK": "1"}, {"BAD_PACKAGES": "1"}):
            with self.subTest(env=env):
                self.assertNotEqual(self.install(**env).returncode, 0)
                self.assertFalse(self.link.is_symlink(), "a link would lead to an nhctl that does not run")
                (self.venv / "left").write_text("from the run that was stopped")
                self.assert_installed(self.install())
                self.assertFalse((self.venv / "left").exists())
                shutil.rmtree(self.venv)
                self.link.unlink()

    def test_never_makes_the_environment_with_itself(self):
        self.assert_installed(self.install())
        before = self.snapshot()
        self.assert_nothing_changed(before, self.install("--python", str(self.venv / "bin" / "python3")))
        # The environment is active in this shell, and its packages are broken.
        (self.brew / "python3").unlink()
        (self.venv / "packages").unlink()
        before = self.snapshot()
        path = f"{self.venv}/bin:{self.base}/stubs:/usr/bin:/bin"
        self.assert_nothing_changed(before, self.install(path=path), "no Python 3.11 or later")
        self.python(self.intel / "python3", minor=14)
        self.assert_installed(self.install(path=path))

    def test_repairs_its_own_environment(self):
        self.assert_installed(self.install())
        for name, damage in {"packages gone": lambda: (self.venv / "packages").unlink(), "Python gone": lambda: (self.venv / "bin" / "python3").unlink(),
                             "only the mark": lambda: [shutil.rmtree(self.venv / "bin"), (self.venv / "packages").unlink()]}.items():
            with self.subTest(name):
                damage()
                self.assert_installed(self.install())


if __name__ == "__main__":
    unittest.main()
