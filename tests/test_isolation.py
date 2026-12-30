"""However the tests are run, they never use the owner's instance settings or the real state folders.

Without `-t .`, as in `python3 -m unittest discover -s tests`, unittest reads the modules without going through
tests/__init__.py. That is why every module imports tests first. If nhctl came first, the real config/instance.yaml would be
read, and the other tests would use its values too.

The rules that close things off (tests/__init__.py) are checked with two files made for the test. The real settings and the
home folder are never opened.
"""

from __future__ import annotations

import ast
import contextlib
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from tests import own_folders

ROOT = Path(__file__).resolve().parent.parent


class RefusedTest(unittest.TestCase):
    """What is closed off inside the test process."""

    def refused(self, call, *args) -> None:
        with self.assertRaises(tests.IsolationError):
            call(*args)
        # A blocked attempt makes the whole run fail. These were made on purpose, so they are removed.
        self.assertTrue(tests.violations.pop())

    def test_guarded_file(self):
        self.refused(open, tests.GUARDED_SAMPLE)
        with tempfile.TemporaryDirectory() as folder:
            link = Path(folder, "link")
            link.symlink_to(tests.GUARDED_SAMPLE)
            self.refused(open, link)
            for call, *args in ((os.remove, tests.GUARDED_SAMPLE), (os.chmod, tests.GUARDED_SAMPLE, 0o600), (os.truncate, tests.GUARDED_SAMPLE, 0),
                                (os.link, tests.GUARDED_SAMPLE, Path(folder, "same")), (os.rename, link, tests.GUARDED_SAMPLE)):
                with self.subTest(call.__name__):
                    self.refused(call, *args)

    def test_command_under_another_name(self):
        with tempfile.TemporaryDirectory() as folder:
            link = Path(folder, "tool")
            link.symlink_to("/usr/bin/security")
            for command in ("/usr/bin/security", str(link)):
                with self.subTest(command):
                    self.refused(subprocess.run, [command, "help"])

    def test_other_host(self):
        with socket.socket() as connection:
            self.refused(connection.connect, ("192.0.2.1", 9))
        with socket.socket(type=socket.SOCK_DGRAM) as connection:
            self.refused(connection.sendto, b"x", ("192.0.2.1", 9))
        self.refused(socket.getaddrinfo, "example.com", 80)

    def test_home_folder_named_by_the_environment(self):
        """When HOME is another folder than that of the user, the settings in it are closed off too."""
        with tempfile.TemporaryDirectory() as home:
            pointer = Path(home, ".config", "needs-human", "instance")
            pointer.parent.mkdir(parents=True)
            pointer.write_text("/nonexistent\n", encoding="utf-8")
            result = subprocess.run([sys.executable, "-c", f"import tests; open({str(pointer)!r})"], cwd=ROOT, env={**os.environ, "HOME": home},
                                    capture_output=True, text=True)
        self.assertEqual(result.returncode, 3)
        self.assertIn(f"tests reached outside the test environment:\n  open {pointer}", result.stderr)

    def test_end_of_the_run_next_to_folders_of_the_user(self):
        """When a folder that is removed at the end has the name of a user's folder in the current folder, the blocked attempt is still
        reported and the temporary folder is removed."""
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "home").mkdir()
            code = f"""
import sys
sys.path.insert(0, {str(ROOT)!r})
import tests
print(tests._BASE)
try:
    open("home/file.txt")
except tests.IsolationError:
    pass
"""
            result = subprocess.run([sys.executable, "-c", code], cwd=folder, env={**os.environ, "HOME": "home"}, capture_output=True, text=True)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("tests reached outside the test environment:\n  open home/file.txt\n", result.stderr)
        self.assertFalse(os.path.exists(result.stdout.strip()))

    def test_folders_named_by_the_user(self):
        """The instance, state and login folders named by the pointer file and by environment variables cannot be read by this process or its
        children, wherever they are."""
        volume = "/System/Volumes/Data"
        with tempfile.TemporaryDirectory() as folder:
            base = Path(os.path.realpath(folder))
            cases = {
                "absolute": (
                    f"{base}/pointed", {"HOME": f"{base}/home", "NHCTL_INSTANCE_DIR": f"{base}/instance", "NHCTL_STATE_DIR": f"{base}/state",
                                        "GH_CONFIG_DIR": f"{base}/gh", "NH_WATCH_DIR": f"{base}/watch", "CODEX_HOME": f"{base}/codex"},
                    ["pointed", "instance", "state", "gh", "watch", "codex", "other/bin/nhctl"]),
                # gh looks up a relative path in the working directory and does not replace ~. nhctl replaces ~ with the home folder.
                "as written": (
                    "~/pointed", {"HOME": "home", "GH_CONFIG_DIR": "gh", "XDG_CONFIG_HOME": "~", "NH_WATCH_DIR": "~/watch", "CLAUDE_CONFIG_DIR": "./codex"},
                    ["home/pointed", "gh", "~", "home/watch", "codex"]),
            }
            if os.path.exists(f"{volume}{base}"):
                # macOS shows the same folder under two paths, and the sandbox only knows the shorter one.
                cases["on the data volume"] = f"{base}/pointed", {"HOME": f"{volume}{base}/~", "GH_CONFIG_DIR": f"{volume}{base}/gh"}, ["~", "gh"]
            files = {name: base / name if name.endswith("nhctl") else base / name / "file.txt" for _pointer, _env, closed in cases.values() for name in closed}
            for path in files.values():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("mark", encoding="utf-8")
            pointer, installed = (base / "home" / name for name in (".config/needs-human/instance", ".local/bin/nhctl"))
            for path in (pointer, installed):
                path.parent.mkdir(parents=True)
            installed.symlink_to(base / "other" / "bin" / "nhctl")
            for how, (text, env, closed) in cases.items():
                pointer.write_text(f"{text}\n", encoding="utf-8")
                code = f"""
import sys
sys.path.insert(0, {str(ROOT)!r})
import tests
rules = tests._profile().splitlines()
for folder, path in {[(str(base / name), str(files[name])) for name in closed]!r}:
    try:
        print(open(path).read())
    except tests.IsolationError:
        tests.violations.pop()
        print("refused", f'(deny file-read-data (subpath "{{folder}}"))' in rules)
"""
                # No new sandbox can be started inside a sandbox, so for child processes the text of the rules is checked here. SandboxTest
                # checks that the rules really work.
                with self.subTest(how):
                    result = subprocess.run([sys.executable, "-c", code], cwd=base, env={**os.environ, **env}, capture_output=True, text=True)
                    self.assertEqual((result.returncode, result.stdout.splitlines()), (0, ["refused True"] * len(closed)), result.stderr)

    def test_agent_folder_in_another_spelling(self):
        """When an agent folder around the checkout is written with other upper and lower case, the names on the way to the checkout can still be
        seen."""
        with tempfile.TemporaryDirectory() as folder:
            base = Path(os.path.realpath(folder))
            root = base / ".codex" / "worktrees" / "c"
            root.mkdir(parents=True)
            others = [other for other in (base / ".CODEX", base / "other") if other == base / "other" or other.exists()]
            with self.places(home=str(base), root=str(root), agents=map(str, others)), mock.patch.object(tests, "_RULES", {}):
                tests._RULES.update(tests._make_rules())
                rules = tests._profile().splitlines()
        self.assertEqual([other for other in others if f'(deny file-read* (subpath "{other}"))' in rules], [base / "other"])

    def test_innermost_folder_decides(self):
        """Home, checkout, temporary folder and Python can each be inside any other. The user's settings, state and login folders stay closed even
        in there."""
        cases = {
            "home in the checkout": (
                dict(home="/c/tmp/user", root="/c", temporary="/c/tmp/t"), ["/c/tests/a.py", "/c/tmp/t/a", "/etc/a"], ["/c/tmp/user", "/c/tmp/user/a"]),
            "home in the temporary folder of the checkout": (dict(home="/c/tmp/user", root="/c", temporary="/c/tmp"), ["/c/a", "/c/tmp/a"], ["/c/tmp/user/a"]),
            "checkout in a folder of an agent": (
                dict(home="/h", root="/h/.codex/worktrees/c", temporary="/t", agents=["/h/.codex"]), ["/h/.codex/worktrees/c/a"], ["/h/.codex/a", "/h/a"]),
            "state in the checkout": (dict(home="/h", root="/h/c", temporary="/t", guarded=["/h/c/tmp/state"]), ["/h/c/tmp/a"], ["/h/c/tmp/state/a"]),
            "Python in the home folder": (
                dict(home="/h", root="/h/c", temporary="/t", guarded=["/h/.local/state"], python="/h/.local"), ["/h/.local/lib/a"], ["/h/.local/state/a", "/h/a"]),
            "Python at the top of the home folder": (dict(home="/h", root="/h/c", temporary="/t", python="/h"), ["/h/c/a"], ["/h/a", "/h/lib/a"]),
        }
        for name, (places, opened, closed) in cases.items():
            with self.subTest(name):
                rules = self.rules(**places)
                self.assertEqual({path: tests._may_read(path, rules) for path in opened + closed},
                                 {**dict.fromkeys(opened, True), **dict.fromkeys(closed, False)})

    @staticmethod
    @contextlib.contextmanager
    def places(home="/h", root="/h/c", temporary="/t", guarded=(), agents=(), python="/python", search=()):
        with mock.patch.multiple(tests, _OWN=own_folders.OwnFolders([home], list(guarded), list(agents)), ROOT=Path(root), _BASE=Path(temporary, "nhctl-test")), \
                mock.patch.object(tests, "_temporary_root", lambda: temporary + os.sep), \
                mock.patch.multiple(sys, prefix=python, base_prefix=python, exec_prefix=python, path=list(search), executable=f"{python}/bin/python3"):
            yield

    def rules(self, **places) -> dict:
        with self.places(**places):
            return tests._make_rules()

    def test_places_where_the_tests_do_not_start(self):
        """When a folder that must be open is inside the user's settings, state or login folders, the tests do not start. No part of those folders
        is opened again."""
        state, agent = {"guarded": ["/h/.local/state"]}, {"agents": ["/h/.codex"]}
        cases = (
            ("", dict(temporary="/h/tmp", **state)), ("", dict(temporary="/h/c/tmp", search=["/h/c", "/h/lib"], **state)),
            ("", dict(root="/h/.codex/w/c", temporary="/h/.codex/w/c/tmp", search=["/h/.codex/w/c"], **agent)),
            ("temporary folder", dict(temporary="/h/.local/state", **state)), ("temporary folder", dict(temporary="/h/.local/state/a/b", **state)),
            ("temporary folder", dict(temporary="/h/.codex/tmp", **agent)),
            ("temporary folder", dict(root="/h/.codex/w/c", temporary="/h/.codex/tmp", **agent)),
            ("temporary folder", dict(root="/h/.codex/w/c", temporary="/h/.codex/w/c/state/t", guarded=["/h/.codex/w/c/state"], **agent)),
            ("temporary folder is the home", dict(temporary="/h")), ("checkout is the home", dict(root="/h")),
            ("search path", dict(search=["/lib", "/h/.local/state/lib"], **state)), ("search path", dict(python="/h/.codex/python", **agent)),
            ("checkout", dict(root="/h/.local/state/c", **state)), ("checkout", dict(guarded=["/h/c"])),
        )
        for problem, places in cases:
            with self.subTest(places), self.places(**places):
                found = own_folders.misplaced(tests._OWN, tests.ROOT, [places.get("temporary", "/t")], tests._python_folders())
                self.assertTrue(found.startswith(f"the {problem}") if problem else not found, found)

    def test_state_in_a_checkout_in_the_folder_of_an_agent(self):
        """A checkout inside an agent folder is open, but the state folder in there stays closed, whichever path names the agent folder."""
        with tempfile.TemporaryDirectory() as folder:
            base = Path(os.path.realpath(folder))
            root = base / "a" / "c"
            (root / "s").mkdir(parents=True)
            agent = base / "another-and-much-longer-path-of-the-same-folder"
            agent.symlink_to(base / "a")
            own = own_folders.OwnFolders([], [str(root / "s")], [str(agent)])
            self.assertEqual(own_folders.misplaced(own, root, [str(root / "t")]), "")
            self.assertIn("which belongs to the user", own_folders.misplaced(own, root, [str(root / "s" / "t")]))

    def test_checkout_named_as_the_users_own_folder(self):
        """When an environment variable or the pointer names this checkout itself, the tests do not start. If it stayed open, the user's settings
        could be read."""
        with tempfile.TemporaryDirectory() as home:
            pointer = Path(home, ".config", "needs-human", "instance")
            pointer.parent.mkdir(parents=True)
            pointer.write_text(f"{ROOT}\n", encoding="utf-8")
            for env in ({name: str(ROOT)} for name in ("NHCTL_INSTANCE_DIR", "NHCTL_STATE_DIR", "GH_CONFIG_DIR", "HOME")):
                with self.subTest(env=list(env)):
                    env = {"HOME": home} if "HOME" in env else env
                    result = subprocess.run([sys.executable, "-c", "import tests"], cwd=ROOT, env={**os.environ, **env}, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 3, result.stderr)
                    self.assertIn(f"the tests did not start: the checkout {ROOT} is {ROOT}, which belongs to the user", result.stderr)
            # The installed nhctl may be the one of this checkout.
            pointer.unlink()
            installed = Path(home, ".local", "bin", "nhctl")
            installed.parent.mkdir(parents=True)
            installed.symlink_to(ROOT / "bin" / "nhctl")
            result = subprocess.run([sys.executable, "-c", "import tests; open(tests.ROOT / 'bin' / 'nhctl').close()"], cwd=ROOT, env={**os.environ, "HOME": home},
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_settings_named_as_a_place_for_the_tests(self):
        """When the real settings folder is given as the temporary folder or on the search path of Python, neither this process nor its children can
        read it, and nothing is written to it."""
        with tempfile.TemporaryDirectory() as folder:
            home, instance = Path(folder, "home"), Path(folder, "Instance")
            (home / ".config" / "needs-human").mkdir(parents=True)
            (home / ".config" / "needs-human" / "instance").write_text(f"{instance}\n", encoding="utf-8")
            mark = instance / "config" / "instance.yaml"
            mark.parent.mkdir(parents=True)
            mark.write_text("mark", encoding="utf-8")
            Path(folder, "link").symlink_to(mark.parent)
            other_case = Path(folder, "INSTANCE", "config")
            before = os.stat(mark.parent).st_mtime_ns
            code = f"import subprocess, sys, tests; print(open({str(mark)!r}).read()); subprocess.run([sys.executable, '-I', '-c', 'print(1)'])"
            for name in ("TMPDIR", "TEMP", "TMP", "PYTHONPATH"):
                for place in (mark.parent, Path(folder, "link"), *([other_case] if other_case.exists() else [])):
                    with self.subTest(name=name, place=place.name):
                        env = {key: value for key, value in os.environ.items() if key not in ("TMPDIR", "TEMP", "TMP")}
                        result = subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT, env={**env, "HOME": str(home), name: str(place)},
                                                capture_output=True, text=True)
                        self.assertEqual((result.returncode, result.stdout), (3, ""), result.stderr)
                        self.assertIn("the tests did not start: the ", result.stderr)
                        self.assertEqual(os.stat(mark.parent).st_mtime_ns, before)

    def test_link_among_the_examples(self):
        """Things are closed off before the examples and issue forms are read. No file of the user is copied through a link in there."""
        for name in ("tests/fixtures/instance/note.txt", "tests/fixtures/instance/more", "templates/instance/issue-forms/en/extra.yml"):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                root, home = Path(folder, "copy"), Path(folder, "home")
                mark = home / ".config" / "needs-human" / "mark.txt"
                mark.parent.mkdir(parents=True)
                mark.write_text("mark", encoding="utf-8")
                for part in ("tests", "templates", "tools"):
                    shutil.copytree(ROOT / part, root / part, ignore=shutil.ignore_patterns("__pycache__"))
                (root / "nhctl").mkdir()
                shutil.copy(ROOT / "nhctl" / "former.py", root / "nhctl")
                (root / name).symlink_to(mark if "." in Path(name).name else mark.parent)
                (root / "tmp").mkdir()
                env = {**os.environ, "HOME": str(home), **dict.fromkeys(own_folders.TEMPORARY_VARIABLES, str(root / "tmp"))}
                result = subprocess.run([sys.executable, "-B", "-c", "import tests"], cwd=root, env=env,
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertIn("tests reached outside the test environment", result.stderr)

    def test_rest_of_the_home_folder(self):
        home = tests._OWN.homes[0]
        self.refused(os.listdir, home)
        self.refused(open, os.path.join(home, "needs-human-no-such-file"))
        self.refused(open, os.path.join(home, "needs-human-no-such-file"), "w")

    def test_settings_of_the_user_are_removed(self):
        """If the variables of the closed folders stayed in the test environment, tests that try the checks in a checkout inside such a folder
        would fail."""
        code = "import os, tests; print([name for name, value in os.environ.items() if value.startswith('/nonexistent/')])"
        env = {**os.environ, **{name: f"/nonexistent/{name}" for name in own_folders._VARIABLES + own_folders._AGENT_VARIABLES}}
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
        # macOS refuses a second sandbox inside the first and says so on stderr. The outer one still applies.
        self.assertEqual((result.returncode, result.stdout), (0, "[]\n"))


class SandboxTest(unittest.TestCase):
    """What the operating system closes off for processes started by the tests. They do not have the checks inside Python."""

    def setUp(self):
        if tests.UNSANDBOXED:
            self.skipTest(tests.UNSANDBOXED)

    def child(self, code: str) -> str:
        """The name of the exception when it was blocked, otherwise the output."""
        wrapped = f"import os, socket, subprocess\ntry:\n    print({code})\nexcept OSError as exc:\n    print(type(exc).__name__)"
        result = subprocess.run([sys.executable, "-I", "-c", wrapped], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.stderr, "")
        return result.stdout.strip()

    def test_guarded_file(self):
        self.assertEqual(self.child(f"open({str(tests.GUARDED_SAMPLE)!r}).read()"), "PermissionError")
        with tempfile.TemporaryDirectory() as folder:
            link = Path(folder, "link")
            link.symlink_to(tests.GUARDED_SAMPLE)
            self.assertEqual(self.child(f"open({str(link)!r}).read()"), "PermissionError")

    def test_home_folder(self):
        """The rest of the home folder cannot even be listed. This checkout and Python can be read."""
        self.assertEqual(self.child(f"os.listdir({tests._OWN.homes[0]!r})"), "PermissionError")
        self.assertEqual(self.child(f"len(open({str(ROOT / 'README.md')!r}).read()) > 0"), "True")

    def test_read_only_file(self):
        self.assertEqual(self.child(f"open({str(tests.READ_ONLY_SAMPLE)!r}).read().strip()"), "sample")
        self.assertEqual(self.child(f"open({str(tests.READ_ONLY_SAMPLE)!r}, 'a')"), "PermissionError")

    def test_commands(self):
        self.assertEqual(self.child("subprocess.run(['/usr/bin/security', 'help'])"), "PermissionError")
        self.assertEqual(self.child("subprocess.run(['/bin/sh', '-c', '/usr/bin/security help 2>/dev/null']).returncode"), "126")

    def test_network(self):
        self.assertEqual(self.child("socket.create_connection(('192.0.2.1', 9), timeout=5)"), "PermissionError")
        self.assertEqual(self.child("socket.getaddrinfo('example.com', 80)"), "gaierror")
        with socket.create_server(("127.0.0.1", 0)) as server:
            self.assertEqual(self.child(f"socket.create_connection({server.getsockname()!r}).close()"), "None")


class IsolationTest(unittest.TestCase):
    def test_every_module_imports_tests_before_nhctl(self):
        for path in sorted((ROOT / "tests").glob("test_*.py")):
            with self.subTest(module=path.name):
                roots = [name for name in self.imported(path) if name in ("tests", "nhctl")]
                self.assertEqual(roots[:1], ["tests"], "write import tests before nhctl")

    def test_discover_without_top_level_directory(self):
        with tempfile.TemporaryDirectory() as home:
            env = {"HOME": home, "PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"}
            result = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_board.py"],
                                    cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(os.listdir(home), [])

    @staticmethod
    def imported(path: Path) -> list:
        """The top-level packages that a module imports, in the order in which they are written."""
        names = []
        for statement in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(statement, ast.Import):
                names += [alias.name.split(".")[0] for alias in statement.names]
            elif isinstance(statement, ast.ImportFrom):
                names.append((statement.module or "").split(".")[0])
        return names


if __name__ == "__main__":
    unittest.main()
