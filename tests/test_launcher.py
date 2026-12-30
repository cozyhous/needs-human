"""How the launcher (bin/nhctl) chooses a Python.

The tests do not depend on the Pythons and packages of this machine. They copy the launcher to a temporary repository and
replace the Homebrew folder in it with a temporary folder. The Pythons in there are fakes that call the Python of the tests
without site-packages (-S), and the nhctl package is a fake too.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - prepares the test environment before nhctl is imported

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = ROOT / "bin" / "nhctl"
HOMEBREW = "/opt/homebrew/bin"
INTEL = "/usr/local/bin"

# A fake Python. Every time it runs, it writes down its path, pretends to have the given version and packages, and then becomes the
# real Python (the PID stays the same).
FAKE_PYTHON = """#!/bin/sh
printf '%s\\n' "$0" >>"{calls}"
code=$2
shift 2
PYTHONPATH="{packages}" exec "{python}" -S -c "import sys, sysconfig
sys.version_info = (3, {minor}, 0, 'final', 0)
sys.base_prefix = sys.prefix
sysconfig.get_path = lambda name: '{stdlib}'
$code" "$@"
"""

FAKE_CLI = """import json, os, sys

def main(args):
    if args[:1] == ["fail"]:
        sys.stderr.write("nhctl: real error\\n")
        return 3
    print(json.dumps({"args": args, "stdin": sys.stdin.read(), "pid": os.getpid(), "minor": sys.version_info[1],
                      "leaked": [name for name in os.environ if "FIND_PYTHON" in name]}, ensure_ascii=False))
    return 0
"""

CRYPTOGRAPHY = ("__init__", "hazmat/__init__", "hazmat/primitives/__init__", "hazmat/primitives/hashes",
                "hazmat/primitives/serialization", "hazmat/primitives/asymmetric/__init__",
                "hazmat/primitives/asymmetric/padding", "hazmat/primitives/asymmetric/rsa")

# A shell without execfail, such as dash, ends with the error when exec fails (/bin/sh on macOS is bash).
HAS_EXECFAIL = subprocess.run(["/bin/sh", "-c", "shopt -s execfail"], capture_output=True).returncode == 0

ARGS = ("issue", "with spaces and ümläuts", "", "two\nlines", "--body=$HOME `x` \"y\" 'z'", "*")
STDIN = "standard input\nsecond line é\n"


def write(path: Path, text: str, mode: int = 0o644) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)
    return path


class LauncherCase(unittest.TestCase):
    def setUp(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.brew = self.base / "brew"
        self.local = self.base / "local"
        self.calls = self.base / "calls"
        self.root = self.base / "checkout"
        text = LAUNCHER.read_text(encoding="utf-8")
        self.assertIn(f"homebrew={HOMEBREW}\n", text)
        self.assertIn(f"intel={INTEL} ", text)
        self.intel = self.base / "intel"
        write(self.root / "bin" / "nhctl", text.replace(HOMEBREW, str(self.brew)).replace(INTEL, str(self.intel)), 0o755)
        self.repair = f"How to repair it: run {self.root / 'install.sh'}"
        write(self.root / "nhctl" / "__init__.py", "")
        write(self.root / "nhctl" / "cli.py", FAKE_CLI)
        self.nhctl = self.base / "home" / "nhctl"
        for folder in (self.brew, self.intel, self.local, self.nhctl.parent, self.base / "tools", self.base / "stdlib"):
            folder.mkdir()
        self.nhctl.symlink_to(self.root / "bin" / "nhctl")
        write(self.base / "managed" / "EXTERNALLY-MANAGED", "")
        # PATH only has the commands that the launcher uses, so that the python3 of this machine is not seen.
        for name in ("readlink", "dirname"):
            (self.base / "tools" / name).symlink_to(shutil.which(name))
        for packages in ("full", "no-yaml", "broken"):
            for module in CRYPTOGRAPHY:
                write(self.base / "packages" / packages / "cryptography" / f"{module}.py", "")
        for packages in ("full", "no-cryptography", "broken"):
            write(self.base / "packages" / packages / "yaml.py", "")
        write(self.base / "packages" / "broken" / "cryptography" / "__init__.py", "raise RuntimeError('first line\\nsecond line')")
        (self.base / "packages" / "none").mkdir()

    def python(self, path: Path, minor: int = 15, packages: str = "full", managed: bool = False) -> Path:
        """Makes a fake Python."""
        return write(path, FAKE_PYTHON.format(
            calls=self.calls, packages=self.base / "packages" / packages, python=sys.executable, minor=minor,
            stdlib=self.base / ("managed" if managed else "stdlib"),
        ), 0o755)

    def launch(self, *args: str, cwd: "Path | None" = None, **env: str) -> subprocess.CompletedProcess:
        """Runs nhctl. In the result, pid is the process that was started and ran holds the paths of the fake Pythons that ran, in order."""
        self.calls.write_text("", encoding="utf-8")
        process = subprocess.Popen(
            [str(self.nhctl), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            encoding="utf-8", cwd=cwd or self.base,
            env={"PATH": f"{self.local}:{self.base / 'tools'}", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", **env},
        )
        out, err = process.communicate(STDIN, timeout=60)
        result = subprocess.CompletedProcess(process.args, process.returncode, out, err)
        result.pid = process.pid
        result.ran = [str(Path(line).relative_to(self.base)) for line in self.calls.read_text(encoding="utf-8").splitlines()]
        return result

    def assert_command_ran(self, result: subprocess.CompletedProcess, minor: int) -> None:
        """The command ran with that minor version, in the process that was started, and got all arguments and the standard input."""
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "args": list(ARGS), "stdin": STDIN, "pid": result.pid, "minor": minor, "leaked": [],
        })

    def assert_nothing_works(self, result: subprocess.CompletedProcess) -> None:
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertNotIn("Traceback", result.stderr)


class DefaultPythonTest(LauncherCase):
    """When the default Python works, it is run once and nothing else happens."""

    def test_homebrew_python_runs_once(self):
        self.python(self.brew / "python3")
        self.python(self.brew / "python3.16", minor=16)
        result = self.launch(*ARGS)
        self.assert_command_ran(result, 15)
        self.assertEqual((result.stderr, result.ran), ("", ["brew/python3"]))

    def test_link_with_another_name(self):
        """Somebody may keep a second link with a name that they are used to."""
        link = self.nhctl.with_name("other")
        link.symlink_to(self.nhctl)
        self.nhctl = link
        self.python(self.brew / "python3.14", minor=14)
        for packages, minor in (("full", 15), ("none", 14)):
            with self.subTest(packages=packages):
                self.python(self.brew / "python3", packages=packages)
                self.assert_command_ran(self.launch(*ARGS), minor)

    def test_exit_code_and_stderr_of_command(self):
        self.python(self.brew / "python3")
        result = self.launch("fail")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (3, "", "nhctl: real error\n"))

    def test_path_python_without_homebrew(self):
        self.python(self.local / "python3", minor=11)
        result = self.launch(*ARGS)
        self.assert_command_ran(result, 11)
        self.assertEqual((result.stderr, result.ran), ("", ["local/python3"]))

    def test_shim_as_only_path_python(self):
        """When the python3 on PATH is a shim itself, it is used as it is."""
        self.python(self.base / "shims" / "python3")
        result = self.launch(*ARGS, PATH=f"{self.base / 'shims'}:{self.base / 'tools'}")
        self.assert_command_ran(result, 15)
        self.assertEqual(result.ran, ["shims/python3"])

    def test_module_in_working_directory_is_not_imported(self):
        self.python(self.brew / "python3")
        write(self.base / "work" / "yaml.py", "raise ImportError('a file in the working directory')")
        write(self.base / "work" / "nhctl" / "__init__.py", "raise ImportError('a file in the working directory')")
        result = self.launch(*ARGS, cwd=self.base / "work")
        self.assert_command_ran(result, 15)
        self.assertEqual(result.ran, ["brew/python3"])

    def test_repository_import_error_is_shown_as_it_is(self):
        self.python(self.brew / "python3")
        self.python(self.brew / "python3.14", minor=14)
        for code in ("import no_such_module", "from nhctl import no_such_name", "raise RuntimeError('a bug')"):
            with self.subTest(code=code):
                write(self.root / "nhctl" / "cli.py", code + "\n")
                result = self.launch("whoami")
                self.assertEqual((result.returncode, result.stdout, result.ran), (1, "", ["brew/python3"]))
                self.assertIn("Traceback", result.stderr)
                self.assertIn(str(self.root / "nhctl" / "cli.py"), result.stderr)
                self.assertNotIn("Install:", result.stderr)


class FallbackTest(LauncherCase):
    """When the default Python does not work, a python3.N in the same folder is used."""

    def assert_fallback(self, result: subprocess.CompletedProcess, used: str, minor: int, *notice: str) -> None:
        self.assert_command_ran(result, minor)
        line = result.stderr.splitlines()[-1]
        self.assertTrue(line.startswith(f"nhctl: ran with {self.base / used}."), result.stderr)
        for text in notice:
            self.assertIn(text, line)

    def test_missing_or_broken_packages(self):
        self.python(self.brew / "python3.14", minor=14)
        cases = {"none": "yaml", "no-yaml": "yaml", "no-cryptography": "cryptography", "broken": "first line second line"}
        for packages, reason in cases.items():
            with self.subTest(packages=packages):
                default = self.python(self.brew / "python3", packages=packages)
                result = self.launch(*ARGS)
                self.assert_fallback(result, "brew/python3.14", 14, f"{default}: ", reason, self.repair)
                self.assertEqual(len(result.stderr.splitlines()), 1)
                self.assertEqual(result.ran, ["brew/python3", "brew/python3", "brew/python3.14", "brew/python3.14"])

    def test_notice_never_asks_to_change_the_python_of_homebrew(self):
        self.python(self.brew / "python3", packages="none", managed=True)
        self.python(self.brew / "python3.14", minor=14)
        result = self.launch(*ARGS)
        self.assert_fallback(result, "brew/python3.14", 14, self.repair)
        self.assertNotIn("pip", result.stderr)

    def test_homebrew_of_an_intel_mac(self):
        self.python(self.brew / "python3", packages="none")
        self.python(self.intel / "python3.14", minor=14)
        self.python(self.local / "python3", minor=13)
        self.python(self.local / "python3.13", minor=13)
        self.assert_fallback(self.launch(*ARGS), "intel/python3.14", 14)
        result = self.launch(*ARGS, PATH=f"{self.intel}:{self.base / 'tools'}")
        self.assert_fallback(result, "intel/python3.14", 14)

    def test_old_default(self):
        """An earlier version is not used, even when it has the packages. Nobody is told to install packages for it."""
        default = self.python(self.brew / "python3", minor=10)
        self.python(self.brew / "python3.11", minor=11)
        result = self.launch(*ARGS)
        self.assert_fallback(result, "brew/python3.11", 11, f"{default}: Python 3.10", self.repair)
        self.assertNotIn("pip install", result.stderr)

    @unittest.skipUnless(HAS_EXECFAIL, "/bin/sh has no execfail")
    def test_default_that_cannot_be_executed(self):
        self.python(self.brew / "python3.14", minor=14)
        for name, text in (("wrong shebang", "#!/no/such/interpreter\n"), ("unknown binary", "\x7f\0\0\0\n")):
            with self.subTest(name):
                default = write(self.brew / "python3", text, 0o755)
                self.assert_fallback(self.launch(*ARGS), "brew/python3.14", 14, f"{default}: does not run")

    def test_default_that_is_missing(self):
        self.python(self.brew / "python3.14", minor=14)
        dangling, plain = self.brew / "python3", self.brew / "python3"
        cases = {"missing": lambda: None, "broken link": lambda: dangling.symlink_to(self.base / "gone"),
                 "not executable": lambda: write(plain, "")}
        for name, prepare in cases.items():
            with self.subTest(name):
                (self.brew / "python3").unlink(missing_ok=True)
                prepare()
                result = self.launch(*ARGS)
                self.assert_fallback(result, "brew/python3.14", 14, "python3: does not run")
                self.assertEqual(result.ran, ["brew/python3.14"] * 2)

    def test_newest_usable_version_first(self):
        self.python(self.brew / "python3", packages="none")
        self.python(self.brew / "python3.15", packages="none")
        write(self.brew / "python3.14", "#!/bin/sh\nkill -ABRT $$\n", 0o755)
        write(self.brew / "python3.13", "#!/bin/sh\nread line\necho junk\n", 0o755)  # reads the standard input
        write(self.brew / "python3.16", "#!/bin/sh\necho ok\nexit 42\n", 0o755)
        self.python(self.brew / "python3.12", minor=12)
        for name, minor in (("python3.11", 11), ("python3.9", 9), ("python3.10", 10), ("python3.16-config", 16)):
            self.python(self.brew / name, minor=minor)
        result = self.launch(*ARGS)
        self.assert_fallback(result, "brew/python3.12", 12)
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertEqual(result.ran, ["brew/python3", "brew/python3", "brew/python3.15", "brew/python3.12", "brew/python3.12"])

    def test_folder_of_path_python(self):
        self.python(self.brew / "python3", packages="none")
        self.python(self.brew / "python3.15", packages="none")
        self.python(self.local / "python3", minor=13)
        self.python(self.local / "python3.13", minor=13)
        result = self.launch(*ARGS)
        self.assert_fallback(result, "local/python3.13", 13)
        self.assertNotIn("local/python3", result.ran)

    def test_homebrew_folder_comes_before_newer_version(self):
        self.python(self.brew / "python3", packages="none")
        self.python(self.brew / "python3.11", minor=11)
        self.python(self.local / "python3", minor=14)
        self.python(self.local / "python3.14", minor=14)
        self.assert_fallback(self.launch(*ARGS), "brew/python3.11", 11)

    def test_same_folder_is_searched_once(self):
        self.python(self.brew / "python3", packages="none")
        self.python(self.brew / "python3.15", packages="none")
        result = self.launch(PATH=f"{self.brew}:{self.base / 'tools'}")
        self.assert_nothing_works(result)
        self.assertEqual(result.ran.count("brew/python3.15"), 1)

    def test_never_runs_shims(self):
        shims = self.base / "manager" / "shims"
        for minor in (12, 13):
            self.python(shims / f"python3.{minor}", minor=minor)
        self.python(shims / "python3", minor=13)
        (self.base / "alias").symlink_to(shims)
        (shims / "nested").mkdir()
        (self.base / "inside").symlink_to(shims / "nested")
        self.python(self.brew / "python3", packages="none")
        (self.brew / "python3.13").symlink_to("../manager/shims/python3.13")
        (self.brew / "hop").symlink_to(shims / "python3.12")
        (self.brew / "python3.12").symlink_to("hop")
        (self.brew / "python3.14").symlink_to("python3.14")
        for folder in (shims, f"{shims}/.", f"{shims}/", self.base / "alias", self.base / "inside" / ".."):
            with self.subTest(folder=str(folder)):
                result = self.launch(PATH=f"{folder}:{self.base / 'tools'}")
                self.assert_nothing_works(result)
                self.assertEqual(result.ran, ["brew/python3", "brew/python3"])

    def test_link_outside_shims_is_used(self):
        self.python(self.brew / "python3", packages="none")
        self.python(self.base / "cellar" / "3.14" / "python3.14", minor=14)
        (self.brew / "python3.14").symlink_to("../cellar/3.14/python3.14")
        self.assert_fallback(self.launch(*ARGS), "brew/python3.14", 14)

    def test_error_of_command_comes_before_notice(self):
        """The watch scripts keep only the first 300 characters of stderr when nhctl fails."""
        self.python(self.brew / "python3", packages="none")
        self.python(self.brew / "python3.14", minor=14)
        result = self.launch("fail")
        lines = result.stderr.splitlines()
        self.assertEqual((result.returncode, result.stdout, lines[0], len(lines)), (3, "", "nhctl: real error", 2))

    def test_repository_import_error_after_fallback(self):
        self.python(self.brew / "python3", packages="none")
        self.python(self.brew / "python3.14", minor=14)
        write(self.root / "nhctl" / "cli.py", "import no_such_module\n")
        result = self.launch("whoami")
        self.assertEqual(result.returncode, 1)
        self.assertIn("ModuleNotFoundError: No module named 'no_such_module'", result.stderr)
        self.assertEqual(result.ran[2:], ["brew/python3.14"] * 2)


class EnvironmentTest(LauncherCase):
    """The environment that install.sh made in the tool folder (.venv), which has a file with its mark."""

    def setUp(self):
        super().setUp()
        self.venv = self.root / ".venv"
        self.python(self.brew / "python3", minor=14)
        self.python(self.venv / "bin" / "python3", minor=13)
        self.mark = write(self.venv / "needs-human.txt", "made by install.sh\n")

    def test_marked_environment_comes_first(self):
        result = self.launch(*ARGS)
        self.assert_command_ran(result, 13)
        self.assertEqual((result.stderr, result.ran), ("", ["checkout/.venv/bin/python3"]))
        chosen = self.python(self.local / "chosen", minor=12)
        self.assert_command_ran(self.launch(*ARGS, NHCTL_PYTHON=str(chosen)), 12)

    def test_environment_of_somebody_else_is_not_used(self):
        self.mark.unlink()
        result = self.launch(*ARGS)
        self.assert_command_ran(result, 14)
        self.assertEqual((result.stderr, result.ran), ("", ["brew/python3"]))
        self.mark.write_text("made by install.sh\n", encoding="utf-8")
        self.venv.rename(self.base / "moved")
        self.venv.symlink_to(self.base / "moved")
        self.assertEqual(self.launch(*ARGS).ran, ["brew/python3"])

    def test_python_of_the_environment_is_gone(self):
        """This happens when Homebrew removes the version with which the environment was made."""
        python = self.venv / "bin" / "python3"
        python.unlink()
        python.symlink_to(self.base / "gone")
        self.assert_command_ran(self.launch(*ARGS), 14)

    def test_packages_of_the_environment_are_broken(self):
        self.python(self.venv / "bin" / "python3", minor=13, packages="none")
        result = self.launch(*ARGS)
        self.assert_command_ran(result, 14)
        self.assertIn(f"ran with {self.brew / 'python3'}. The default Python does not work ({self.venv / 'bin' / 'python3'}: No module named 'yaml'). {self.repair}", result.stderr)
        (self.brew / "python3").unlink()
        self.python(self.local / "python3", minor=12)
        self.assert_command_ran(self.launch(*ARGS), 12)


class NothingWorksTest(LauncherCase):
    def test_lists_tried_pythons_and_install_command(self):
        default = self.python(self.brew / "python3", packages="none", managed=True)
        older = self.python(self.brew / "python3.14", minor=14, packages="no-cryptography")
        crashing = write(self.brew / "python3.13", "#!/bin/sh\nkill -ABRT $$\n", 0o755)
        result = self.launch("whoami")
        self.assert_nothing_works(result)
        self.assertEqual(result.stderr.splitlines(), [
            "nhctl: No usable Python interpreter found. It must be 3.11 or later and have cryptography and PyYAML.",
            f"Install: Python 3.11 or later, if none is listed below. Then run {self.root / 'install.sh'}",
            "Checked:",
            f"  {default}: No module named 'yaml'",
            f"  {older}: No module named 'cryptography'",
            f"  {crashing}: does not run",
        ])

    def test_no_python_at_all(self):
        result = self.launch("whoami")
        self.assert_nothing_works(result)
        self.assertIn("Install: Python 3.11 or later", result.stderr)
        self.assertIn("python3: does not run", result.stderr)


    def test_path_of_installer_can_be_pasted_into_a_shell(self):
        moved = self.base / "it's a $HOME" / "checkout"
        shutil.copytree(self.root, moved)
        self.nhctl.unlink()
        self.nhctl.symlink_to(moved / "bin" / "nhctl")
        command = self.launch("whoami").stderr.splitlines()[1].partition("Then run ")[2]
        self.assertEqual(shlex.split(command), [str(moved / "install.sh")])

    def test_install_command_can_be_pasted_into_a_shell(self):
        chosen = self.python(self.base / "my venv's $HOME" / "python3", packages="none")
        result = self.launch("whoami", NHCTL_PYTHON=str(chosen))
        self.assert_nothing_works(result)
        command = result.stderr.splitlines()[1].removeprefix("Install: ")
        self.assertEqual(shlex.split(command), [str(chosen), "-m", "pip", "install", "cryptography", "PyYAML"])


class ExplicitPythonTest(LauncherCase):
    """When NHCTL_PYTHON is set, only that one is used."""

    def setUp(self):
        super().setUp()
        self.python(self.brew / "python3")
        self.python(self.brew / "python3.14", minor=14)

    def test_path_or_name(self):
        chosen = self.python(self.local / "python3.12", minor=12)
        for value in (str(chosen), "python3.12"):
            with self.subTest(value=value):
                result = self.launch(*ARGS, NHCTL_PYTHON=value)
                self.assert_command_ran(result, 12)
                self.assertEqual((result.stderr, result.ran), ("", ["local/python3.12"]))

    def test_empty_value_means_default(self):
        self.assert_command_ran(self.launch(*ARGS, NHCTL_PYTHON=""), 15)

    def test_unusable_choice_fails_without_search(self):
        chosen = self.local / "chosen"
        cases = {
            "no packages": (lambda: self.python(chosen, packages="none"), "No module named 'yaml'"),
            "earlier version": (lambda: self.python(chosen, minor=10), "Python 3.10"),
            "missing": (chosen.unlink, "does not run"),
        }
        if HAS_EXECFAIL:
            cases["wrong format"] = (lambda: write(chosen, "#!/no/such/interpreter\n", 0o755), "does not run")
        for name, (prepare, reason) in cases.items():
            with self.subTest(name):
                prepare()
                result = self.launch("whoami", NHCTL_PYTHON=str(chosen))
                self.assert_nothing_works(result)
                self.assertIn("The interpreter specified by NHCTL_PYTHON does not work, and nhctl will not try another one.", result.stderr)
                self.assertIn(f"  {chosen}: {reason}", result.stderr)
                self.assertEqual(set(result.ran) - {"local/chosen"}, set())


class RealLauncherTest(unittest.TestCase):
    """The launcher of the repository with the real nhctl package."""

    def test_runs_with_this_python(self):
        env = dict(os.environ, NHCTL_PYTHON=sys.executable)
        result = subprocess.run([str(LAUNCHER), "config", "get", "repository"], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertRegex(result.stdout, r"^[\w-]+/[\w-]+\n$")

    def test_checks_every_package_nhctl_imports(self):
        """All external modules that nhctl imports are checked. If one were left out, nhctl would not look for another Python when it is missing."""
        checked = re.search(r"^check='\n(.*?)^'$", LAUNCHER.read_text(encoding="utf-8"), re.M | re.S).group(1)
        used = set()
        for path in (ROOT / "nhctl").rglob("*.py"):
            used |= self.imported(path.read_text(encoding="utf-8"))
        self.assertTrue(used)
        self.assertEqual(used, self.imported(checked))

    @staticmethod
    def imported(code: str) -> set:
        """The external modules that are imported, and the names from them."""
        names = set()
        for node in ast.walk(ast.parse(code)):
            if isinstance(node, ast.Import):
                names |= {(alias.name, "") for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level:
                names |= {(node.module, alias.name) for alias in node.names}
        return {(module, name) for module, name in names if module.split(".")[0] not in sys.stdlib_module_names}


if __name__ == "__main__":
    unittest.main()
