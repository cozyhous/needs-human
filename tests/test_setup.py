"""`nhctl setup`: the steps that make the repository, the board and the files of an instance."""

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import cli, config
from nhctl.errors import NhctlError
from nhctl.setup import base, board, labels, orca, run, yamltext
from nhctl.setup.base import Tools, cleaned

from tests.setup_world import BEFORE, LATE, LOST, FakeTools, Killed, SetupCase

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = "config/instance.yaml"


class YamlTest(unittest.TestCase):
    def test_changes_one_value_and_nothing_else(self):
        text = (ROOT / "templates" / "instance" / SETTINGS).read_text(encoding="utf-8")
        changed = yamltext.set_values(text, {"board.number": 7, "board.id": "PVT_x", "github_app.app_id": "12", "watch.started": "2030-01-31", "operator.bot": None})
        old, new = text.splitlines(), changed.splitlines()
        self.assertEqual(len(old) - 1, len(new))
        self.assertEqual([line.split("#")[0].strip() for line in new if line not in old], ["number: 7", "id: PVT_x", "app_id: '12'", "started: '2030-01-31'"])
        self.assertTrue(all("#" in line for line in new if line not in old), "the comment behind a value stays")

    def test_forms_of_a_file(self):
        for text, values, expected in (
            ("a: 1\ng:\n  # x: 1\nb: 2\n", {"g.x": 5}, "a: 1\ng:\n  x: 5\nb: 2\n"),
            ("a: 1\ng:\nb: 2", {"g.y.z": "q"}, "a: 1\ng:\n  y:\n    z: q\nb: 2\n"),
            ("g:\n  a: 1\n\n# c\nh: 1\n", {"g.b": 2}, "g:\n  a: 1\n  b: 2\n\n# c\nh: 1\n"),
            ("l:\n  - a\n  - b # c\n# end\nz: 1\n", {"l": ["c"]}, "l: [c]\n# end\nz: 1\n"),
            ("l:\n  - a\n# end\nz: 1\n", {"l": None}, "# end\nz: 1\n"),
            ("a:   # why\nb: 1\n", {"a": "x: y"}, "a: 'x: y'  # why\nb: 1\n"),
            ("g:\n  a: 1\n", {"g.b": None}, "g:\n  a: 1\n"),
        ):
            with self.subTest(text=text, values=values):
                self.assertEqual(yamltext.set_values(text, values), expected)

    def test_refuses_what_it_cannot_change_safely(self):
        for text in ("g: {a: 1}\n", "g: x\n", "g:\n  a: |\n    1\n    2\n", "b: &x {a: 1}\ng: *x\n"):
            with self.subTest(text=text), self.assertRaisesRegex(NhctlError, "Change it by hand"):
                yamltext.set_values(text, {"g.a": 2})

    def test_adds_an_entry_to_a_list(self):
        text = "# top\nlist:\n  - key: a\n    x:\n      - 1\n  # last word\nend: 1\n"
        self.assertEqual(yamltext.add_entry(text, "list", {"key": "b", "x": [2]}), "# top\nlist:\n  - key: a\n    x:\n      - 1\n\n  - key: b\n    x:\n    - 2\n  # last word\nend: 1\n")
        for text in ("list: []\n", "list: [{key: a}]\n"):
            with self.subTest(text=text), self.assertRaisesRegex(NhctlError, "Add it by hand"):
                yamltext.add_entry(text, "list", {"key": "b"})


class BaseTest(unittest.TestCase):
    def test_output_of_programs_is_cleaned(self):
        token = "gho_" + "a1B2" * 9
        text = cleaned(f"fatal: https://hooks.example.com/x/{token} said\n no; see https://github.com/alice/inbox.git, token {token} at {'0123456789' * 4}")
        self.assertEqual(text, f"fatal: <address> said no; see https://github.com/alice/inbox.git, token <...> at {'0123456789' * 4}")
        self.assertNotIn(token[:20], text)

    def test_programs_get_a_clean_environment(self):
        given = {"NHCTL_INSTANCE_DIR": "/other", "NHCTL_PYTHON": "x", "NH_WATCH_DIR": "x", "GIT_DIR": "x", "GH_REPO": "x", "GH_HOST": "x", "CP_REPO": "x", "KEPT": "y"}
        before = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(before)))
        os.environ.update(given)
        os.environ.pop("NHCTL_STATE_DIR", None)
        found = Tools(Path("/mine")).environment()
        self.assertEqual({name: found.get(name) for name in given}, {**dict.fromkeys(given), "NHCTL_INSTANCE_DIR": "/mine", "KEPT": "y"})
        self.assertNotIn("NHCTL_STATE_DIR", found)
        os.environ["NHCTL_STATE_DIR"] = "/trial"
        self.assertEqual(Tools(Path("/mine")).environment()["NHCTL_STATE_DIR"], "/trial")

    def test_address_of_a_repository(self):
        tools = Tools()
        for address in ("https://github.com/alice/inbox", "https://github.com/alice/inbox.git", "git@github.com:alice/inbox.git", "ssh://git@github.com/alice/inbox.git"):
            self.assertEqual(tools.repository_of(address), "alice/inbox", address)
        for address in ("https://github.example.com/alice/inbox", "https://x" "@github.com/alice/inbox", "/tmp/alice/inbox", "https://github.com/alice", "file:///alice/inbox"):
            self.assertIsNone(tools.repository_of(address), address)


class ManualTest(unittest.TestCase):
    """The tables of the manual and the data in the code are the same."""

    def setUp(self):
        self.text = (ROOT / "docs" / "manual" / "en" / "setup.md").read_text(encoding="utf-8")

    def test_labels(self):
        listed = {name: (color, text) for name, color, text in re.findall(r'^gh label create "([^"]+)"\s.*--color (\w+) --description "([^"]+)"', self.text, re.M)}
        self.assertEqual(listed, {**labels.LABELS, "project:needs-human": labels.TOOL_PROJECT_LABEL, "project:<key>": (labels.PROJECT_COLOR, "Project <project name>")})

    def test_views(self):
        table = self.text.split("| View | Filter |", 1)[1].split("\n\n", 1)[0].splitlines()[2:]
        listed = []
        for line in table:
            name, text, group, sort = [cell.strip() for cell in line.strip("|").split("|")][:4]
            field, direction = sort.split(", ")
            listed.append((name, "" if text == "none" else text.strip("`"), "" if group == "none" else group, field, {"ascending": "asc", "descending": "desc"}[direction]))
        self.assertEqual(listed, [(view.name, view.filter, view.group, view.sort, view.direction) for view in board.VIEWS])
        self.assertEqual([view.name for view in board.VIEWS if view.columns], ["All"])

    def test_fields(self):
        for name, wanted in board.OPTIONS.items():
            if name != "Status":
                self.assertIn(f'--name {name} ', re.sub(r" +", " ", self.text))
                self.assertIn(f'"{",".join(option[0] for option in wanted)}"', self.text)


class WayTest(SetupCase):
    """An installation from an empty home folder to the end of the final check."""

    def test_with_a_bot(self):
        self.install_until("trial")
        code, out, err = self.nhctl("setup", "status", "--json")
        self.assertEqual({step["step"]: step["state"] for step in json.loads(out)["steps"]}, dict.fromkeys((step.name for step in run.STEPS), "done"), err)
        self.assertEqual(code, 0)
        self.assertEqual(self.git("log", "--format=%s", "--reverse").splitlines(), [
            "Start the instance of needs-human (nhctl setup repository)", "Add the project app (nhctl setup project)", "Set the board (nhctl setup board)", "Make the issue forms (nhctl setup forms)",
            "Set the GitHub App (nhctl setup app)", "Set the installation of the GitHub App (nhctl setup installation)",
            "Note the start of the watches (nhctl setup watches)", "Set paths.rules_files (nhctl setup settings)",
        ])
        self.assertEqual((self.git("status", "--porcelain"), self.git("rev-parse", "HEAD")), ("", self.world.main()))
        found, made = self.world.repository(), self.world.the_board()
        self.assertEqual((found["private"], found["description"]), (True, "Questions, decisions, reviews and approvals (needs-human)"))
        self.assertEqual({label["name"]: (label["color"], label["description"]) for label in found["labels"]} | {**labels.LABELS, "project:app": ("0e8a7d", "Project App")},
                         {label["name"]: (label["color"], label["description"]) for label in found["labels"]})
        self.assertEqual((made["title"], [option["name"] for option in self.world.options("Project")]), ("Needs Human", ["needs-human", "app"]))
        self.assertEqual([option["name"] for option in self.world.options("Status")], [option[0] for option in board.OPTIONS["Status"]])
        self.assertEqual([view["name"] for view in made["views"]["nodes"]], [view.name for view in board.VIEWS])
        self.assertEqual(self.settings()["repository_id"], found["id"])
        self.assertEqual((self.settings()["board"]["number"], self.settings()["board"]["id"]), (made["number"], made["id"]))
        self.assertIn('assignees: ["alice"]', self.world.on_github(".github/ISSUE_TEMPLATE/decision.yml"))
        code, out, err = self.nhctl("config", "check")
        self.assertEqual((code, err), (0, ""), out)

    def test_without_a_bot(self):
        self.install_until("trial", bot=False)
        code, out, _err = self.nhctl("setup", "status")
        self.assertEqual((code, set(re.findall(r"(?m)^\w+\t(done|to do|for a person|waiting|blocked|left out|unknown)\t", out))), (0, {"done", "left out"}))
        self.assertEqual((self.world.automations, self.world.issues), ([], {}))
        self.assertNotIn("bot", self.settings()["operator"])
        self.assertNotIn("orca", (self.world.folder / "registry" / "agents.yaml").read_text(encoding="utf-8").replace("orca:", ""))

    def test_nothing_is_written_by_status_and_plan(self):
        for last in (None, "settings", "repository", "project", "labels", "board", "views"):
            if last:
                self.install_until(last) if last == "settings" else self._next(last)
            before = self.snapshot()
            self.nhctl("setup", "status")
            for step in run.STEPS:
                options = ("--folder", self.world.folder, *self.ANSWERS) if step.name == "settings" and last is None else ()
                self.nhctl("setup", "plan", step.name, *options)
            self.assertEqual(self.snapshot(), before, last)

    def _next(self, step):
        options = {"project": ("--key", "app", "--name", "App", "--folder", self.project_folder, "--orca-repo", "app", "--terminal-title", "app-main")}.get(step, ())
        self.apply(step, *options)

    def test_nothing_is_written_later(self):
        for last in ("installation", "watches", "skills", "rules", "bot", "webhook", "automations", "trial"):
            self.install_until(last)
            before = self.snapshot()
            self.nhctl("setup", "status")
            for step in run.STEPS:
                self.nhctl("setup", "plan", step.name)
            self.assertEqual(self.snapshot(), before, last)

    def test_second_run_changes_nothing(self):
        self.install_until("trial")
        self.world.journal.clear()
        for step in run.STEPS:
            known, out = self.plan(step.name)
            self.assertIsNone(known, out)
        self.assertEqual(self.world.journal, [])

    def test_a_language_and_other_values(self):
        self.done("settings", "--folder", self.world.folder, *self.ANSWERS, "--set", "language=ko")
        self.assertNotIn("language", self.settings()["operator"])
        self.done("repository")
        self.done("settings", "--set", "timezone=Asia/Seoul", "--set", "paths.rules_files=/a/x.md:/b/y.md", "--set", "watch.request.stale_days=5", "--set", "link_bare_numbers=false", "--set", "update.automatic=false")
        found = self.settings()
        self.assertEqual((found["timezone"], found["paths"]["rules_files"], found["watch"]["request"]["stale_days"], found["link_bare_numbers"], found["update"]["automatic"]), ("Asia/Seoul", ["/a/x.md", "/b/y.md"], 5, False, False))
        self.assertEqual(self.git("rev-parse", "HEAD"), self.world.main())


class RefusalTest(SetupCase):
    """What is somebody else's, or is not as it was, stays as it is."""

    def test_answers_that_are_wrong(self):
        folder = ("--folder", self.world.folder)
        self.assert_refused("settings", *folder, "--set", "board.number=3", says="The step board fills it in")
        self.assert_refused("settings", *folder, "--set", "nonsense=3", says="no key of the settings")
        self.assert_refused("settings", *folder, "--set", "timezone=Mars/Base", says="must be an IANA time zone")
        self.assert_refused("settings", *folder, "--set", "owner", says="takes key=value")
        self.assert_refused("settings", *folder, "--set", "repository=inbox", says="must look like owner/name")
        self.assert_refused("settings", *folder, "--set", "timezone=UTC", "--set", "timezone=Asia/Seoul", says="timezone is given twice")
        self.assert_refused("settings", *folder, "--set", "operator.bot=Operator", "--unset", "operator.bot", says="operator.bot is given twice, with --set and with --unset")

    def test_first_plan_says_what_it_is_for(self):
        """Before the first file is there: another repository, item or folder has to be seen now, not after it was used."""
        answers = ("--folder", self.world.folder, *self.ANSWERS, "--set", "github_app.keychain.service=other-key", "--set", "paths.watch_dir=~/watches")
        _known, out = self.plan("settings", *answers)
        for line in (f"instance folder: {self.world.folder} (from --folder)", "repository: alice/inbox (ID not known yet)", "Keychain item: other-key of the account alice",
                     f"state folder: {self.world.home}/.local/state/needs-human", f"{self.world.home}/watches"):
            self.assertIn(line, out.replace("\t", ": "))
        with mock.patch.dict(os.environ, {config.STATE_DIR_ENV: str(self.world.home / "elsewhere")}):
            self.assertIn(f"{self.world.home}/elsewhere (from {config.STATE_DIR_ENV}, not from the settings)", self.plan("settings", *answers)[1])
        self.assertFalse(self.world.folder.exists())

    def test_everything_missing_is_named_at_once(self):
        code, out = self.apply("settings", "--folder", self.world.folder)
        self.assertEqual(code, 1)
        for key in ("owner", "repository", "operator.bot"):
            self.assertIn(f"--set {key}=", out)

    def test_pointer_file_of_another_instance(self):
        pointer = self.world.home / ".config" / "needs-human" / "instance"
        pointer.parent.mkdir(parents=True)
        for make in (lambda: pointer.write_text("/somewhere/else\n", encoding="utf-8"), lambda: pointer.symlink_to("/nowhere")):
            make()
            self.assert_refused("settings", "--folder", self.world.folder, *self.ANSWERS, says="is there already")
            pointer.unlink()
        pointer.write_text("/somewhere/else\n", encoding="utf-8")
        code, out, _err = self.nhctl("--instance", self.world.folder, "setup", "plan", "settings", *self.ANSWERS)
        known = re.search(r"^plan\t(\w+)", out, re.M).group(1)
        code, out, err = self.nhctl("--instance", self.world.folder, "setup", "apply", "settings", *self.ANSWERS, "--yes", "--plan", known)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("belongs to another instance (/somewhere/else) and stays as it is", out)
        self.assertEqual(pointer.read_text(encoding="utf-8"), "/somewhere/else\n")

    def test_folder_that_changes_right_before_a_file_names_it(self):
        """Every command without --instance would work with what is there then."""
        pointer = self.world.home / ".config" / "needs-human" / "instance"
        other, before = self.world.home / "other", self.world.home / "before"

        def link():
            self.world.folder.rename(before)
            self.world.folder.symlink_to(other)

        def another_checkout():
            self.world.folder.rename(before)
            other.rename(self.world.folder)

        def another_repository():
            self.git("remote", "set-url", "origin", "https://github.com/alice/other.git")

        def no_file():
            (self.world.folder / "registry" / "agents.yaml").unlink()

        for change, says in ((link, "leads to another place now"), (another_checkout, "has commits, but it is no instance|no instance"), (another_repository, "another place than alice/inbox"),
                             (no_file, "registry/agents.yaml missing"), (lambda: pointer.write_text("/somewhere/else\n", encoding="utf-8"), "is there now")):
            with self.subTest(says=says):
                self.setUp()
                self.install_until("project")
                pointer.unlink()
                subprocess.run(["git", "init", "--quiet", "-b", "main", str(other)], check=True)
                subprocess.run(["git", "-C", str(other), "commit", "--quiet", "--allow-empty", "-m", "x"], check=True)
                self.assert_stops("settings", "--folder", self.world.folder, says=says, change=change, late=True)
                self.assertEqual(pointer.exists(), "is there now" in says)

    def test_settings_that_change_before_a_file_names_the_folder(self):
        """The plan was for one repository. The settings on the disk name another one when it comes to the last file."""
        settings, pointer = self.world.folder / SETTINGS, self.world.home / ".config" / "needs-human" / "instance"
        known, _out = self.plan("settings", "--folder", self.world.folder, *self.ANSWERS)

        def write(tools, path, content, mode=0o644, new=False, real=FakeTools.write):
            real(tools, path, content, mode, new)
            if path.name == ".gitignore":
                settings.write_text(settings.read_text(encoding="utf-8").replace("alice/inbox", "alice/other"), encoding="utf-8")

        with mock.patch.object(FakeTools, "write", write):
            code, _out, err = self.nhctl("setup", "apply", "settings", "--folder", self.world.folder, *self.ANSWERS, "--yes", "--plan", known)
        self.assertEqual((code, pointer.exists()), (1, False))
        self.assertIn(f"The settings in {self.world.folder} name another repository than when the plan was made. {pointer} was not made", err)

    def test_example_that_was_copied_before(self):
        """The file is there, without a repository, and the same plan fills it in and names the folder."""
        (self.world.folder / "config").mkdir(parents=True)
        shutil.copy(ROOT / "templates" / "instance" / SETTINGS, self.world.folder / SETTINGS)
        _code, out = self.apply("settings", "--folder", self.world.folder, *self.ANSWERS)
        self.assertRegex(out, r"5\. done: \S+/needs-human/instance\nsettings\tto do\t")
        self.assertRegex(out, "-> fill in board.owner .*--set board.owner=<value>\n")
        self.assertEqual((self.world.home / ".config" / "needs-human" / "instance").read_text(encoding="utf-8"), f"{self.world.folder}\n")

    def test_folder_of_somebody_else(self):
        self.world.folder.mkdir()
        (self.world.folder / "thesis.txt").write_text("x", encoding="utf-8")
        self.assert_refused("settings", "--folder", self.world.folder, *self.ANSWERS, says="files that are not of an instance")
        outer = self.world.home / "outer"
        subprocess.run(["git", "init", "--quiet", str(outer)], check=True)
        self.assert_refused("settings", "--folder", outer / "inbox", *self.ANSWERS, says="inside another repository")
        self.assert_refused("settings", "--folder", self.world.home / "tool" / "inbox", *self.ANSWERS, says="in the tool folder")

    def test_folder_with_the_history_of_something_else(self):
        """A checkout that is no instance. Neither a file in it nor one that names it is written."""
        other = self.world.home / "site"
        subprocess.run(["git", "init", "--quiet", "-b", "main", str(other)], check=True)
        subprocess.run(["git", "-C", str(other), "commit", "--quiet", "--allow-empty", "-m", "x"], check=True)
        self.assert_refused("settings", "--folder", other, *self.ANSWERS, says="has commits, but it is no instance: config/instance.yaml, registry/projects.yaml, registry/agents.yaml missing")
        self.assertFalse((self.world.home / ".config" / "needs-human" / "instance").exists())

    def test_folder_on_the_way_that_is_a_link(self):
        elsewhere = self.world.home / "elsewhere"
        web = ("--key", "web", "--name", "Web", "--folder", self.world.home / "work", "--orca-repo", "web", "--terminal-title", "web-main")
        for last, name, step, options in ((None, "config", "settings", ("--folder", self.world.folder, *self.ANSWERS)), ("settings", "registry", "repository", ()),
                                          ("project", "registry", "project", web), ("workflows", ".github", "forms", ())):
            with self.subTest(step=step):
                self.setUp()
                if last:
                    self.install_until(last)
                place = self.world.folder / name
                if place.exists():
                    place.rename(elsewhere)
                else:
                    elsewhere.mkdir()
                    self.world.folder.mkdir(exist_ok=True)
                place.symlink_to(elsewhere)
                self.assert_refused(step, *options, says=f"{re.escape(str(place))} is a link or no folder. Setup only writes inside of")

    def test_first_commit_is_what_the_plan_says(self):
        """The files are in no commit yet, so only the plan says what is in them."""
        self.done("settings", "--folder", self.world.folder, *self.ANSWERS)
        path = self.world.folder / "registry" / "agents.yaml"
        self.assertRegex(self.plan("repository")[1], r"registry/agents.yaml: \d+ lines, SHA-256 \w{16}")
        self.assert_stops("repository", says="is not the plan", change=lambda: path.write_text(path.read_text(encoding="utf-8") + "# mine\n", encoding="utf-8"))
        self.assertEqual(self.world.repositories, {})

    def test_repository_that_exists(self):
        self.done("settings", "--folder", self.world.folder, *self.ANSWERS)
        found = self.world.add_repository()
        self.assert_refused("repository", says=f"setup did not make it: ID {found['id']}, private")
        for number, says in (("77", "does not have the ID 77"), (str(found["id"]), None)):
            code, _out, err = self.nhctl("setup", "adopt", "repository", "--id", number, "--yes")
            self.assertEqual(code, 1 if says else 0, err)
        self.done("repository")
        self.assertEqual((len(self.world.repositories), self.settings()["repository_id"]), (1, found["id"]))
        self.assertIsNone(found["description"], "an adopted repository keeps its description")

    def test_repository_that_was_replaced(self):
        self.install_until("project")
        old = self.world.repository()
        self.world.repositories.clear()
        new = self.world.add_repository()
        for step in ("repository", "labels", "board"):
            self.assert_refused(step, says=f"its ID is {new['id']}, the settings have {old['id']}")
        self.world.repositories = {old["id"]: old}
        old["private"] = False
        self.assert_refused("labels", says="is not private")

    def test_repository_with_a_history_is_not_joined(self):
        self.done("settings", "--folder", self.world.folder, *self.ANSWERS)
        found = self.world.add_repository()
        other = self.base / "other"
        subprocess.run(["git", "clone", "--quiet", str(found["bare"]), str(other)], check=True, capture_output=True)
        for args in (["-c", "user.name=x", "-c", "user.email=x@example.com", "commit", "--quiet", "--allow-empty", "-m", "x"], ["push", "--quiet", "origin", "HEAD:main"]):
            subprocess.run(["git", "-C", str(other), *args], check=True, capture_output=True)
        self.nhctl("setup", "adopt", "repository", "--id", found["id"], "--yes")
        self.assert_refused("repository", says="has commits already.*Clone it")

    def test_other_files_stop_the_first_commit(self):
        self.done("settings", "--folder", self.world.folder, *self.ANSWERS)
        (self.world.folder / "registry" / "notes.txt").write_text("x", encoding="utf-8")
        self.assert_refused("repository", says="other files.*registry/notes.txt")
        self.assertEqual(self.world.repositories, {})

    def test_login_of_somebody_else(self):
        self.install_until("project")
        self.world.accounts["bob"] = {**self.world.accounts["alice"], "login": "bob"}
        self.world.login = "bob"
        for step in ("repository", "labels", "board", "views", "workflows"):
            self.assert_refused(step, says="logged in as bob, but the owner in the settings is alice")

    def test_login_that_changes_between_two_writes(self):
        self.install_until("project")
        self.world.accounts["bob"] = {**self.world.accounts["alice"], "login": "bob"}
        known, _out = self.plan("labels")
        self.world.meanwhile.append(("POST repos/alice/inbox/labels", lambda: setattr(self.world, "login", "bob")))
        self.world.journal.clear()
        code, _out, err = self.nhctl("setup", "apply", "labels", "--yes", "--plan", known)
        self.assertEqual((code, [what for what in self.world.journal if what.startswith("gh")]), (1, ["gh POST repos/alice/inbox/labels"]), err)
        self.assertIn("logged in as bob, but the owner in the settings is alice", err)

    def test_login_that_changes_before_the_repository_is_made(self):
        """GitHub makes it in the account of the login, whatever the plan says."""
        self.world.accounts["bob"] = {**self.world.accounts["alice"], "login": "bob", "id": 1003}
        self.done("settings", "--folder", self.world.folder, *self.ANSWERS)
        self.assert_stops("repository", says="logged in as bob, but the owner in the settings is alice", change=lambda: setattr(self.world, "login", "bob"), late=True)
        self.assertEqual(self.world.repositories, {})
        self.world.login = "alice"
        self.assert_stops("repository", says="The account alice is another one than when the plan was made. Nothing was made", change=lambda: self.world.accounts["alice"].update(id=1009), late=True)
        self.assertEqual(self.world.repositories, {})

    def test_login_that_changes_with_the_request(self):
        """The last moment that no look can cover: what GitHub has made then is not used."""
        self.world.accounts["bob"] = {**self.world.accounts["alice"], "login": "bob", "id": 1003}
        self.done("settings", "--folder", self.world.folder, *self.ANSWERS)
        self.world.meanwhile.append(("POST user/repos", lambda: setattr(self.world, "login", "bob")))
        code, out = self.apply("repository")
        self.assertEqual(code, 1)
        self.assertRegex(out, r"GitHub has made the repository bob/inbox \(ID \d+\), not alice/inbox.*nothing was written into it")
        self.assertEqual((self.world.main("bob/inbox"), self.settings().get("repository_id")), (None, None))
        self.world.login = "alice"
        mark = re.search(r"nhctl setup apply repository --not-made (\S+) --yes", out).group(1)
        self.assertIn(f"--not-made {mark} --yes", self.plan("repository")[1])
        self.assertEqual(self.nhctl("setup", "apply", "repository", "--not-made", mark, "--yes")[0], 0)
        self.done("repository")
        self.assertEqual(self.settings()["repository_id"], self.world.repository()["id"])

    def test_label_that_somebody_makes_again(self):
        """With the same values, but it is another label."""
        self.install_until("project")
        found = self.world.repository()["labels"]
        found.append({"id": 77, "name": "type:decision", "color": "000000", "description": "mine"})
        for late in (False, True):
            self.assert_stops("labels", says="is not as it was when the plan was made" if late else "is not the plan", late=late, change=lambda: found[-1].update(id=found[-1]["id"] + 1))

    def test_board_that_exists(self):
        self.install_until("labels")
        repository = self.world.repository()
        for title, linked in (("Needs Human", ()), ("Something", (repository,))):
            found = self.world.add_board(title, linked=linked)
            self.assert_refused("board", says=f"setup did not make: .*{title}, number {found['number']}, ID {found['id']}")
        code, _out, err = self.nhctl("setup", "adopt", "board", "--id", next(iter(self.world.boards)), "--yes")
        self.assertRegex(err, "is not linked to alice/inbox")
        self.assertEqual(self.nhctl("setup", "adopt", "board", "--id", found["id"], "--yes")[0], 0)
        self.done("board")
        self.assertEqual((len(self.world.boards), found["title"], self.settings()["board"]["id"]), (2, "Something", found["id"]))

    def test_board_that_everybody_can_see(self):
        self.install_until("labels")
        found = self.world.add_board("Something", linked=(self.world.repository(),), public=True)
        self.assertRegex(self.nhctl("setup", "adopt", "board", "--id", found["id"], "--yes")[2], f"is public.*Make it private in its settings first: {found['url']}/settings")
        found["public"] = False
        self.assertEqual(self.nhctl("setup", "adopt", "board", "--id", found["id"], "--yes")[0], 0)
        self.done("board")
        found["public"] = True
        for step in ("board", "views", "workflows"):
            self.assert_refused(step, says="is public, so everybody would see the names of the projects")

    def test_two_linked_boards_with_the_title(self):
        self.install_until("labels")
        ids = [self.world.add_board("Needs Human", linked=(self.world.repository(),))["id"] for _ in range(2)]
        self.assert_refused("board", says=f"{ids[0]}.*{ids[1]}")

    def test_board_of_somebody_else_in_the_settings(self):
        self.install_until("board")
        made = self.world.the_board()
        made["repositories"]["nodes"] = []
        self.assert_refused("board", says="is not linked to alice/inbox")
        self.assert_refused("views", says="is not linked to alice/inbox")

    def test_options_with_values_stay(self):
        """A field of a board in use gets the missing options and loses none, also not one that nhctl does not know."""
        self.install_until("board")
        made = self.world.the_board()
        made["items"]["totalCount"] = 3
        status = next(field for field in made["fields"]["nodes"] if field["name"] == "Status")
        status["options"] = [{"id": "d1", "name": "Done", "color": "RED", "description": "mine"}] + [option for option in status["options"] if option["name"] != "Draft"]
        kept = {option["id"]: option for option in status["options"]}
        self.done("board")
        now = self.world.options("Status")
        self.assertEqual({option["id"]: option for option in now if option["id"] in kept}, kept)
        self.assertEqual({option["name"] for option in now}, {*(option[0] for option in board.OPTIONS["Status"]), "Done"})

    def test_card_that_comes_before_the_options_are_dropped(self):
        """An option of GitHub may go only as long as no card can have it."""
        self.install_until("labels")
        found = self.world.add_board("Something", linked=(self.world.repository(),))
        self.assertEqual(self.nhctl("setup", "adopt", "board", "--id", found["id"], "--yes")[0], 0)
        known, out = self.plan("board")
        self.assertIn("Todo, Done can go, because the board has no items", out)
        real = self.world._graphql

        def answer(body):
            # Somebody files an issue after the plan was compared: the settings are on GitHub then, and the fields come next.
            if "node(id:" in body["query"] and any(what == "git push" for what in self.world.journal):
                found["items"]["totalCount"] = 1
            return real(body)

        self.world.journal.clear()
        self.world._graphql = answer
        code, _out, err = self.nhctl("setup", "apply", "board", "--yes", "--plan", known)
        self.assertEqual(code, 1)
        self.assertIn("The board has items now, and one of them may have Todo or Done. Nothing was changed", err)
        self.assertEqual([option["name"] for field in found["fields"]["nodes"] if field["name"] == "Status" for option in field["options"]], ["Todo", "In Progress", "Done"])
        self.done("board")
        self.assertLessEqual({"Todo", "In Progress", "Done"}, {option["name"] for field in found["fields"]["nodes"] if field["name"] == "Status" for option in field["options"]})

    def test_field_that_changes_after_the_plan(self):
        self.install_until("board")
        options = self.world.options("Kind")
        options.pop()
        self.assert_stops("board", says="is not the plan .* any more", change=lambda: options[0].update(name="Choice"))
        # Right before the write, after the plan was compared.
        known, _out = self.plan("board")
        real = self.world.gh

        def slow(method, path, body, headers, seen=[]):  # noqa: B006
            seen.append(path)
            if self.asked and "node(id:" in str(body):
                options[0]["name"] = "Pick"
            self.asked = self.asked or "node(id:" in str(body)
            return real(method, path, body, headers)

        self.asked, self.world.gh = False, slow
        self.world.journal.clear()
        code, _out, err = self.nhctl("setup", "apply", "board", "--yes", "--plan", known)
        self.assertEqual((code, [what for what in self.world.journal if what.startswith("gh")]), (1, []), err)
        self.assertIn("not as it was when the plan was made", err)

    def test_views_of_somebody_else(self):
        self.install_until("board")
        made = self.world.the_board()
        made["views"]["nodes"].append(self.world._view("Blocked", "TABLE_LAYOUT", "is:closed"))
        made["views"]["nodes"].append(self.world._view("Zu entscheiden", "TABLE_LAYOUT", 'status:"Needs Human"', sort=[("Priority", "asc")]))
        self.apply("views")
        report = self.report("views")
        self.assertEqual(report["state"], "for a person")
        self.assertIn("Needs me: is there as Zu entscheiden", report["facts"])
        self.assertIn("The view Blocked has other settings", report["person"][0])
        self.assertEqual([view["filter"] for view in made["views"]["nodes"] if view["name"] == "Blocked"], ["is:closed"])
        self.assertIn(board.FIRST_VIEW, [view["name"] for view in made["views"]["nodes"]])

    def test_sort_that_only_a_person_can_choose(self):
        """GitHub refuses the sort by Updated for a new view. One run makes all seven and deletes the first one, and status says what is left."""
        self.install_until("board")
        made = self.world.the_board()
        _known, out = self.plan("views")
        self.assertEqual(out.count("GitHub does not let a command sort by Updated"), 2)
        self.assertRegex(out, "the view All of .*\n.*\n   then:  layout BOARD_LAYOUT, filter none, group Project, columns Status, sort none")
        code, out = self.apply("views")
        self.assertEqual([view["name"] for view in made["views"]["nodes"]], [view.name for view in board.VIEWS])
        self.assertEqual((code, self.state("views")), (1, "for a person"), out)
        found = {view["name"]: view for view in made["views"]["nodes"]}
        texts = self.report("views")["person"]
        self.assertEqual(texts[0], f"The view All is not sorted by Updated yet, and no command can do that. Open {made['url']}/views/{found['All']['number']}, click View, then Sort by, then Updated twice "
                         "(the first click sorts ascending, the second one descending). Click Save view, and in the window \"Save display options for …?\" click Save. Without this last Save nothing is saved")
        self.assertIn("The view Decisions is not sorted", texts[1])
        self.assertIn("the order is Needs me, All", texts[2])
        self.assertIn("Not as they have to be yet: All, Decisions", self.nhctl("setup", "confirm", "views", "--yes")[2])
        # Another sort, and a copy that is right while the view itself is not.
        self.world.sort_views()
        for sort in ([("Priority", "asc")], []):
            found["Decisions"]["sortByFields"]["nodes"] = [{"direction": direction.upper(), "field": {"name": name}} for name, direction in sort]
            copied = {**found["Decisions"], "id": "PVTV_copy", "name": "Copy", "sortByFields": {"nodes": [{"direction": "DESC", "field": {"name": "Updated"}}]}}
            made["views"]["nodes"].append(copied)
            self.assertIn("The view Decisions ", self.report("views")["person"][0])
            self.assertIn("Not as they have to be yet: Decisions.", self.nhctl("setup", "confirm", "views", "--yes")[2])
            made["views"]["nodes"].remove(copied)
        # A name of its own does not bring a second one, and one click is not enough.
        found["All"].update(name="Everything", sortByFields={"nodes": [{"direction": "ASC", "field": {"name": "Updated"}}]})
        self.assertRegex(self.report("views")["person"][0], "The view Everything .* Updated once more \\(it is ascending now, and has to be descending\\)")
        self.assertIsNone(self.plan("views")[0])
        for name in ("All", "Decisions"):
            found[name]["sortByFields"]["nodes"] = [{"direction": "DESC", "field": {"name": "Updated"}}]
        self.confirmed("views")
        self.assertEqual(self.state("views"), "done")

    def test_first_view_that_is_left_when_the_others_are_there(self):
        """An older version stopped before it deleted the first view."""
        self.install_until("board")
        made = self.world.the_board()
        first = made["views"]["nodes"][0]
        self.apply("views")
        made["views"]["nodes"].insert(0, first)
        self.assertIn("1. the view View 1", self.plan("views")[1])
        self.apply("views")
        self.assertNotIn(first, made["views"]["nodes"])

    def test_first_view_that_somebody_uses(self):
        changes = {"a card": lambda made: made["items"].update(totalCount=1), "a filter": lambda made: made["views"]["nodes"][0].update(filter="is:open"),
                   "another field": lambda made: made["views"]["nodes"][0]["fields"]["nodes"].append({"name": "Kind"}),
                   "one field less": lambda made: made["views"]["nodes"][0]["fields"]["nodes"].pop(),
                   "a view is gone": lambda made: made["views"]["nodes"].pop(1),
                   "a view was changed": lambda made: made["views"]["nodes"][1].update(filter="is:closed")}
        for name, change in changes.items():
            with self.subTest(name):
                self.setUp()
                self.install_until("board")
                made = self.world.the_board()
                self.assert_stops_at_first_view(made, change)

    def test_first_view_with_other_fields(self):
        """Somebody has set it up before the seven views were made."""
        self.install_until("board")
        made = self.world.the_board()
        made["views"]["nodes"][0]["fields"]["nodes"].append({"name": "Kind"})
        self.assertNotIn("deleted", self.plan("views")[1].partition("effect")[0])
        self.apply("views")
        self.assertEqual(len(made["views"]["nodes"]), len(board.VIEWS) + 1)
        self.assertIn(f"{board.FIRST_VIEW} is still there", " ".join(self.report("views")["facts"]))

    def assert_stops_at_first_view(self, made, change):
        known, _out = self.plan("views")
        self.world.meanwhile.append(("deleteProjectV2View", lambda: None))
        real = self.world._graphql
        # The change comes right after the last view was made.
        done = self.world._new_view

        def new_view(*args):
            answer = done(*args)
            if len(made["views"]["nodes"]) == len(board.VIEWS) + 1:
                change(made)
            return answer

        self.world._new_view = new_view
        code, _out, err = self.nhctl("setup", "apply", "views", "--yes", "--plan", known)
        self.assertEqual((code, self.world._graphql == real), (1, True))
        self.assertIn("It was not deleted", err)
        self.assertIn(board.FIRST_VIEW, [view["name"] for view in made["views"]["nodes"]])

    def test_workflows_that_are_on(self):
        self.install_until("views")
        made = self.world.the_board()
        both = "Pull request linked to issue, Auto-add sub-issues to project"
        report = self.report("workflows")
        self.assertIn(f"On, and has to be off: {both}. ", report["person"][0])
        self.assertIn("go through the whole list there", report["person"][1])
        self.assertIn("Item closed: off", report["facts"])
        self.assertIn(f"Still on: {both}.", self.nhctl("setup", "confirm", "workflows", "--yes")[2])
        self.world.turn_off_workflows()
        self.assertEqual((len(self.report("workflows")["person"]), self.state("workflows")), (1, "for a person"))
        self.confirmed("workflows")
        self.assertEqual(self.state("workflows"), "done")
        # The useful ones, a second one of them, and one that nobody knows yet.
        made["workflows"]["nodes"] = [{"id": name, "name": name, "enabled": True} for name in ("Auto-add to project", "Auto-add to project web", "Auto-archive items", "Something new")]
        self.assertEqual([text.partition(". ")[0] for text in self.report("workflows")["person"]], ["On, and has to be off: Something new"])
        made["workflows"]["nodes"].pop()
        self.assertEqual(self.state("workflows"), "done")
        made["workflows"]["nodes"] = []
        self.assertIn("GitHub lists no workflow of this board", self.report("workflows")["facts"])

    def test_confirmation_is_for_one_board(self):
        self.install_until("workflows")
        record = self.world.home / ".local/state/needs-human/setup/record.json"
        data = json.loads(record.read_text(encoding="utf-8"))
        data["confirmed"]["views"]["board"] = "PVT_other"
        record.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual((self.state("views"), self.state("workflows")), ("for a person", "done"))

    def test_organization(self):
        self.done("settings", "--folder", self.world.folder, "--set", "owner=alice", "--set", "repository=example-org/inbox", "--set", "board.owner=example-org", "--unset", "operator.bot")
        self.done("repository")
        self.done("project", "--key", "app", "--name", "App", "--folder", self.project_folder)
        self.done("board")
        self.apply("views")
        self.assertIn("gh POST orgs/example-org/repos", self.world.journal)
        self.assertEqual(self.world.journal.count("gh POST orgs/example-org/projectsV2/1/views"), 7)

    def test_registry_with_double_entries(self):
        self.install_until("project")
        for options, says in ((("--key", "App", "--folder", self.world.home / "work"), "the same key"), (("--key", "web", "--folder", self.project_folder), "the same workspace folder"),
                              (("--key", "web", "--folder", self.world.home / "gone"), "does not exist")):
            self.assert_refused("project", *options, "--name", "x", "--orca-repo", "x", "--terminal-title", "x", says=says)

    def test_second_project_gets_label_and_option(self):
        self.install_until("forms")
        folder = self.world.home / "work" / "web"
        folder.mkdir()
        out = self.done("project", "--key", "web", "--name", "Web", "--folder", folder, "--orca-repo", "web", "--terminal-title", "web-main")
        self.assertIn("web:claude:main", out)
        self.assertEqual((self.state("labels"), self.state("board"), self.state("forms")), ("done", "done", "to do"))
        self.done("forms")

    def test_unreachable_github(self):
        self.install_until("forms")
        self.world.reachable = False
        code, out, _err = self.nhctl("setup", "status", "--json")
        states = {step["step"]: step["state"] for step in json.loads(out)["steps"]}
        self.assertEqual((code, states["install"], states["settings"], states["project"], states["labels"], states["board"]), (1, "done", "done", "done", "unknown", "unknown"))


class RepeatedSettingsTest(SetupCase):
    def test_same_answers_later(self):
        """Nothing is changed or refused. Another repository or state folder would leave the notes of setup behind."""
        self.install_until("labels")
        before = self.snapshot()
        code, out, err = self.nhctl("setup", "plan", "settings", "--folder", self.world.folder, *self.ANSWERS, "--set", "paths.state_dir=~/.local/state/needs-human")
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn("setup apply", out)
        self.assertEqual(self.snapshot(), before)
        for value in ("repository=alice/other", "paths.state_dir=~/elsewhere"):
            code, out, err = self.nhctl("setup", "plan", "settings", "--set", value)
            self.assertIn(f"{value.split('=')[0]} cannot be changed here any more", out + err)
        self.assertEqual(self.snapshot(), before)


class FileTest(SetupCase):
    """Changes of files: exactly the shown change gets into the commit and to GitHub."""

    CHANGE = ("--set", "timezone=Asia/Seoul")

    def setUp(self):
        super().setUp()
        self.install_until("project")
        self.file = self.world.folder / SETTINGS
        self.start = self.world.main()

    def refused(self, says):
        known, out = self.plan("settings", *self.CHANGE)
        self.assertIsNone(known, out)
        self.assertRegex(out, says)
        self.assertEqual(self.world.main(), self.start)

    def stopped(self, change, says):
        known, _out = self.plan("settings", *self.CHANGE)
        change()
        code, out, err = self.nhctl("setup", "apply", "settings", *self.CHANGE, "--yes", "--plan", known)
        self.assertEqual(code, 1)
        self.assertRegex(out + err, says)
        self.assertEqual(self.world.main(), self.start)

    def append(self, path=None):
        with (path or self.file).open("a", encoding="utf-8") as out:
            out.write("# mine\n")

    def test_changed_file(self):
        self.append()
        self.refused("has changes that are not of this step")

    def test_file_that_is_staged_with_another_content(self):
        text = self.file.read_text(encoding="utf-8")
        self.append()
        self.git("add", SETTINGS)
        self.file.write_text(text, encoding="utf-8")
        self.refused("has staged changes")

    def test_changed_after_the_plan(self):
        self.stopped(self.append, "has changes that are not of this step")

    def test_program_and_link(self):
        self.file.chmod(0o755)
        self.refused("not an ordinary file")
        self.file.chmod(0o644)
        self.file.rename(self.world.home / "elsewhere.yaml")
        self.file.symlink_to(self.world.home / "elsewhere.yaml")
        self.refused("not an ordinary file")

    def test_somebody_commits_or_pushes(self):
        other = self.base / "other"
        subprocess.run(["git", "clone", "--quiet", str(self.world.repository()["bare"]), str(other)], check=True, capture_output=True)
        (other / "x").write_text("x", encoding="utf-8")
        for args in (["add", "x"], ["-c", "user.name=x", "-c", "user.email=x@example.com", "commit", "--quiet", "-m", "x"], ["push", "--quiet", "origin", "main"]):
            subprocess.run(["git", "-C", str(other), *args], check=True, capture_output=True)
        self.start = self.world.main()
        self.refused("are not the same")
        self.git("commit", "--quiet", "--allow-empty", "-m", "mine")
        self.refused("are not the same")

    def test_other_staged_file_stays_staged(self):
        note = self.world.folder / "note.txt"
        note.write_text("x", encoding="utf-8")
        self.git("add", "note.txt")
        self.done("settings", *self.CHANGE)
        self.assertEqual(self.git("status", "--porcelain"), "A  note.txt")
        self.assertEqual(self.git("show", "--name-only", "--format=", "HEAD"), SETTINGS)

    def test_empty_form_that_somebody_staged(self):
        self.done("board")
        form = self.world.folder / ".github" / "ISSUE_TEMPLATE" / "review.yml"
        form.parent.mkdir(parents=True)
        form.write_text("", encoding="utf-8")
        self.git("add", str(form))
        known, out = self.plan("forms")
        self.assertIsNone(known)
        self.assertIn("not of this step", out)

    def test_other_addresses(self):
        for change, back in (
            (("remote", "set-url", "--add", "--push", "origin", "https://github.com/octocat/inbox.git"), ("config", "--unset-all", "remote.origin.pushurl")),
            (("config", "url.https://git.example.com/.insteadOf", "https://github.com/"), ("config", "--unset", "url.https://git.example.com/.insteadOf")),
            (("config", "url.https://github.com/octocat/.pushInsteadOf", "https://github.com/alice/"), ("config", "--unset", "url.https://github.com/octocat/.pushInsteadOf")),
        ):
            with self.subTest(change=change):
                self.git(*change)
                self.refused("another place than alice/inbox")
                self.git(*back)

    def test_address_that_changes_right_before_the_push(self):
        known, _out = self.plan("settings", *self.CHANGE)
        self.world.meanwhile.append(("commit --quiet", lambda: self.git("config", "url.https://github.com/octocat/.pushInsteadOf", "https://github.com/alice/")))
        code, _out, err = self.nhctl("setup", "apply", "settings", *self.CHANGE, "--yes", "--plan", known)
        self.assertEqual((code, self.world.main()), (1, self.start))
        self.assertIn("pushes to another place", err)

    def test_other_branch(self):
        self.git("switch", "--quiet", "-c", "mine")
        self.refused("works on main only")

    def test_other_branch_after_a_stop(self):
        """The change is in no commit yet, and the folder is on a branch of somebody now."""
        self.interrupt("git commit", BEFORE)
        self.git("switch", "--quiet", "-c", "mine")
        head = self.git("rev-parse", "HEAD")
        self.assertRegex(self.plan("settings")[1], "is not on GitHub, and .* is on the branch mine now.*Go back first: git -C .* switch main")
        self.assertRegex(self.plan("labels")[1], "is on the branch mine now")
        self.assertEqual((self.git("rev-parse", "HEAD"), self.world.main()), (head, self.start))
        self.git("switch", "--quiet", "main")
        self.done("settings")

    def test_other_options_after_a_stop(self):
        """What the plan shows is what gets to GitHub, so another wish does not go on with the change that was begun."""
        for what in ("git commit", "git push"):
            with self.subTest(what=what):
                self.setUp()
                self.interrupt(what, BEFORE)
                known, out = self.plan("settings", "--set", "timezone=UTC")
                self.assertIsNone(known)
                self.assertRegex(out, r"asks for something else \(--set timezone=UTC\) than that one did \(--set timezone=Asia/Seoul\). Finish it first: nhctl setup plan settings. Or.* --drop-change --yes")
                self.assertNotIn("+timezone: UTC", out)
                for options in ((), self.CHANGE):
                    known, out = self.plan("settings", *options)
                    self.assertRegex(out, r"(?s)config/instance.yaml:\n.*-timezone: Europe/Berlin\n.*\+timezone: Asia/Seoul\n", "the whole change, also what is written already")
                code, _out, err = self.nhctl("setup", "apply", "settings", "--set", "timezone=UTC", "--yes", "--plan", known)
                self.assertEqual((code, self.world.main()), (1, self.start), err)
                self.done("settings", *self.CHANGE)
                self.assertIn("timezone: Asia/Seoul", self.world.on_github(SETTINGS))
                self.done("settings", "--set", "timezone=UTC")

    def test_header_of_a_change_that_goes_on(self):
        """The first lines of the plan name the item and the folders of the change that is carried out."""
        self.CHANGE = ("--set", "github_app.keychain.service=other-key")
        self.interrupt("git commit", BEFORE)
        self.assertIn("other-key", self.plan("settings")[1].partition("\nsettings\t")[0])

    def test_branch_that_changes_after_a_stop(self):
        """The files that are not written yet are written on main only, and on the commit of the plan."""
        for change, says in ((lambda: self.git("switch", "--quiet", "-c", "mine"), "is on the branch mine now"), (lambda: self.git("commit", "--quiet", "--allow-empty", "-m", "mine"), "is at another commit than when the plan was made")):
            with self.subTest(says=says):
                self.setUp()
                known, _out = self.plan("settings", *self.CHANGE)
                # The change is noted first, then the file is written.
                self.world.stop = (self.world.writes + 2, BEFORE)
                with self.assertRaises(Killed):
                    self.nhctl("setup", "apply", "settings", *self.CHANGE, "--yes", "--plan", known)
                self.world.stop = None
                self.assertIn("not written yet", self.plan("settings")[1])
                text = self.file.read_text(encoding="utf-8")
                self.assert_stops("settings", says=says, change=change, late=True)
                self.assertEqual((self.file.read_text(encoding="utf-8"), self.git("status", "--porcelain"), self.world.main()), (text, "", self.start))

    def test_folder_that_leads_elsewhere_after_the_plan(self):
        """A folder on the way, or the instance folder itself, is another one now."""
        other = self.world.home / "other"

        def move(place):
            place.rename(self.world.home / "before")
            place.symlink_to(other)

        for place, says in ((self.world.folder / "config", "is a link or no folder"), (self.world.folder, "leads to another place now")):
            with self.subTest(place=place):
                self.setUp()
                subprocess.run(["cp", "-R", str(place), str(other)], check=True)
                text = {path: path.read_bytes() for path in other.rglob("*") if path.is_file() and ".git" not in path.parts}
                self.assert_stops("settings", *self.CHANGE, says=says, change=lambda place=place: move(place), late=True)
                self.assertEqual({path: path.read_bytes() for path in text}, text)

    def test_other_branch_right_before_the_first_write(self):
        self.assert_stops("settings", *self.CHANGE, says="is on the branch mine now. Setup works on main only", change=lambda: self.git("switch", "--quiet", "-c", "mine"), late=True)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_another_commit_right_before_the_push(self):
        """What gets to GitHub is the commit that was looked at, whatever the branch is after that."""
        mine = lambda: self.git("commit", "--quiet", "--allow-empty", "-m", "mine")  # noqa: E731
        self.world.meanwhile.append(("commit --quiet", lambda: self.world.meanwhile.append(("ls-remote", mine))))
        code, out = self.apply("settings", *self.CHANGE)
        self.assertEqual((code, self.world.main()), (1, self.start))
        self.assertRegex(out, "There is another commit in .* since the last look. Nothing was pushed")

    def test_plan_for_a_commit_names_it(self):
        """After a stop between the commit and the push, only that commit may be pushed."""
        self.interrupt("git push", BEFORE)
        head = self.git("rev-parse", "HEAD")
        known, out = self.plan("settings")
        self.assertIn(f"commit {head}: Set timezone (nhctl setup settings)", out)
        # With the same files and the same parent, and another message.
        self.git("commit", "--quiet", "--amend", "-m", "mine")
        code, _out, err = self.nhctl("setup", "apply", "settings", "--yes", "--plan", known)
        self.assertEqual((code, self.world.main()), (1, self.start), err)

    def test_hook_that_changes_the_commit(self):
        hook = self.world.folder / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho x >extra.txt\ngit add extra.txt\n", encoding="utf-8")
        hook.chmod(0o755)
        code, out = self.apply("settings", *self.CHANGE)
        self.assertEqual((code, self.world.main()), (1, self.start))
        self.assertIn("It was not pushed", out)

    def test_commit_that_somebody_amends(self):
        self.interrupt("git push", BEFORE)
        self.append(self.world.folder / "registry" / "projects.yaml")
        self.git("commit", "--quiet", "--amend", "-a", "-m", "mine")
        known, out = self.plan("settings")
        self.assertIsNone(known)
        self.assertIn("has another commit now", out)
        self.assertIn("is not on GitHub", self.plan("labels")[1])
        self.assertEqual(self.world.main(), self.start)
        code, out, _err = self.nhctl("setup", "apply", "settings", "--drop-change", "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("are not the same", self.plan("settings", "--set", "timezone=UTC")[1])

    def test_remote_that_went_on(self):
        self.interrupt("git push", BEFORE)
        bare = str(self.world.repository()["bare"])
        tree = subprocess.run(["git", "-C", bare, "rev-parse", "main^{tree}"], capture_output=True, text=True, check=True).stdout.strip()
        commit = subprocess.run(["git", "-C", bare, "-c", "user.name=x", "-c", "user.email=x@example.com", "commit-tree", tree, "-p", "main", "-m", "x"], capture_output=True, text=True, check=True).stdout.strip()
        subprocess.run(["git", "-C", bare, "update-ref", "refs/heads/main", commit], check=True)
        self.assertIn("somebody else has pushed", self.plan("settings")[1])
        self.assertEqual(self.world.main(), commit)

    def test_unfinished_change_comes_first(self):
        self.interrupt("git push", BEFORE)
        self.assertIn("First: nhctl setup plan settings", self.plan("labels")[1])
        self.assertIn("changed, and not on GitHub yet: config/instance.yaml", self.report("settings")["facts"])
        self.done("settings")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.world.main())

    def interrupt(self, what, how):
        """Stops the change of the settings at the write with this name."""
        known, _out = self.plan("settings", *self.CHANGE)
        self.world.meanwhile.append((what.replace("git ", " ") + " ", lambda: setattr(self.world, "stop", (self.world.writes + 1, how))))
        with self.assertRaises(Killed):
            self.nhctl("setup", "apply", "settings", *self.CHANGE, "--yes", "--plan", known)
        self.world.stop = None


class Interruption:
    """A step ends the same way, whatever write it was stopped at. A class for each step, because tools/check runs classes side by side."""

    step = ""
    # The step before it.
    after = None
    # Requests that may still take effect after a stop, or whose answer may get lost.
    SENT = ("gh", "git push", "orca create", "issue create")
    # Commands that may have done their work although they say that they failed.
    RUN = ("orca", "issue", "skills", "watch")

    def prepare(self):
        """What has to happen between the step before and this one."""

    def test_every_write(self):
        if self.after:
            self.install_until(self.after)
        self.prepare()
        kept = self.base.with_name(f"start-{type(self).__name__}")
        state = self.keep(kept)
        self.restore(kept, state)
        self.go(self.step)
        expected, journal = self.end(), list(self.world.journal)
        for number, what in enumerate(journal, 1):
            if self.step == "labels" and 2 < number < len(journal) - 1:
                continue
            # A stop right after a write is the same as one right before the next.
            for how in (BEFORE, LOST, LATE) if what.startswith(self.SENT) else (BEFORE, LOST) if what.startswith(self.RUN) else (BEFORE,):
                with self.subTest(write=f"{number} {what}", how=how):
                    self.restore(kept, state)
                    self.world.stop = (number, how)
                    self.go(self.step)
                    self.assertEqual(self.end(), expected)
                    self.assertEqual(self.made(self.world.journal), self.made(journal))

    def go(self, step):
        """Plans and applies the step until it is done, as an agent does it."""
        options = {
            "settings": ("--folder", self.world.folder, *self.ANSWERS),
            "project": ("--key", "app", "--name", "App", "--folder", self.project_folder, "--orca-repo", "app", "--terminal-title", "app-main"),
        }.get(step, ())
        for _ in range(6):
            try:
                known, out = self.plan(step, *options)
                if known is None and step in ("settings", "project"):
                    # The answers got into the files before the stop.
                    known, out = self.plan(step)
                    options = ()
                if known is None and "--not-made" in out:
                    # The stop was before the request. Only a person can see that, and says so.
                    mark = re.search(r"\(mark (\S+)\)", out).group(1)
                    self.assertNotIn(mark, repr([self.world.repositories, self.world.boards, self.world.automations, self.world.issues]))
                    self.assertEqual(self.nhctl("setup", "apply", step, "--not-made", mark, "--yes")[0], 0)
                    continue
                if known is None:
                    self.assertNotRegex(out, r"(?m)^\w+\t(blocked|unknown)\t", out)
                    return
                self.nhctl("setup", "apply", step, *options, "--yes", "--plan", known)
            except Killed:
                pass
            finally:
                if self.world.stop and self.world.writes >= self.world.stop[0]:
                    self.world.stop = None
        self.fail(f"{step} did not end: {out}")

    def end(self) -> dict:
        """What counts at the end, without the IDs that differ from run to run."""
        folder = self.world.folder
        files = {str(path.relative_to(folder)): re.sub(r"(repository_id: |id: PVT_|number: )\d+", r"\1N", path.read_text(encoding="utf-8"))
                 for path in sorted(folder.rglob("*")) if path.is_file() and ".git" not in path.parts}
        history = self.git("log", "--format=%s") if (folder / ".git").is_dir() else ""
        clean = self.git("status", "--porcelain") == "" and self.git("rev-parse", "HEAD") == self.world.main() if history else None
        boards = [(item["title"], [(field["name"], [option["name"] for option in field.get("options", ())]) for field in item["fields"]["nodes"]],
                   [view["name"] for view in item["views"]["nodes"]]) for item in self.world.boards.values()]
        repositories = [(item["full_name"], item["description"], sorted(label["name"] for label in item["labels"])) for item in self.world.repositories.values()]
        automations = [(item["name"], item["enabled"], orca.found_fields(item)) for item in self.world.automations]
        links = {str(path.relative_to(self.world.home)): os.readlink(path) for name in (".agents", ".claude") for path in (self.world.home / name).glob("skills/*")}
        rules = self.world.home / ".agents" / "AGENTS.md"
        return {"files": files, "history": history, "clean": clean, "boards": boards, "repositories": repositories, "automations": automations, "links": links,
                "rules": rules.read_text(encoding="utf-8") if rules.exists() else None}

    @staticmethod
    def made(journal) -> list:
        """The writes on GitHub and in Orca. Each may happen once, and none may be there that the run without a stop does not have."""
        return sorted(what for what in journal if what.startswith(("gh", "git push", "orca", "issue create")))


class SettingsInterruptionTest(Interruption, SetupCase):
    step = "settings"


class RepositoryInterruptionTest(Interruption, SetupCase):
    step, after = "repository", "settings"


class ProjectInterruptionTest(Interruption, SetupCase):
    step, after = "project", "repository"


class LabelsInterruptionTest(Interruption, SetupCase):
    step, after = "labels", "project"


class BoardInterruptionTest(Interruption, SetupCase):
    step, after = "board", "labels"


class ViewsInterruptionTest(Interruption, SetupCase):
    step, after = "views", "board"


class FormsInterruptionTest(Interruption, SetupCase):
    step, after = "forms", "workflows"


class WatchesInterruptionTest(Interruption, SetupCase):
    step, after = "watches", "installation"


class SkillsInterruptionTest(Interruption, SetupCase):
    step, after = "skills", "watches"


class RulesInterruptionTest(Interruption, SetupCase):
    step, after = "rules", "skills"

    def prepare(self):
        path = self.world.home / ".agents" / "AGENTS.md"
        path.write_text("# Mine\n", encoding="utf-8")
        self.done("settings", "--set", f"paths.rules_files={path}")


class WebhookInterruptionTest(Interruption, SetupCase):
    step, after = "webhook", "bot"


class AutomationsInterruptionTest(Interruption, SetupCase):
    step, after = "automations", "webhook"


class LostRequestTest(SetupCase):
    """A request without an answer that never shows up again."""

    def test_person_says_that_nothing_was_made(self):
        for step, what in (("repository", "gh POST user/repos"), ("board", "gh POST graphql createProjectV2")):
            with self.subTest(step=step):
                self.setUp()
                self.install_until({"repository": "settings", "board": "labels"}[step])
                known, _out = self.plan(step)
                self.world.meanwhile.append(({"repository": "POST user/repos", "board": "never"}[step], lambda: None))
                real = self.world.gh

                def lost(method, path, body, headers, real=real, what=what):
                    if what.split()[-1] in f"{path} {(body or {}).get('query', '')}" and method == "POST" and ("mutation" in str(body) or path == "user/repos"):
                        return base.Result(1, "", "error connecting to api.github.com")
                    return real(method, path, body, headers)

                self.world.gh = lost
                code, _out, err = self.nhctl("setup", "apply", step, "--yes", "--plan", known)
                self.assertEqual(code, 1)
                self.world.gh = real
                self.world.sleeps = 0
                known, out = self.plan(step)
                self.assertIsNone(known)
                mark = re.search(rf"nhctl setup apply {step} --not-made (\S+) --yes", out).group(1)
                self.assertGreaterEqual(self.world.sleeps, 5)
                self.assertIn("cannot find it", self.report(step)["facts"][0])
                self.assertEqual(self.nhctl("setup", "apply", step, "--not-made", mark, "--yes")[0], 0)
                self.done(step)
                self.assertEqual((len(self.world.repositories), len(self.world.boards)), (1, step == "board"))


class CommandTest(SetupCase):
    def test_apply_needs_the_plan_and_a_yes(self):
        for args in (["settings"], ["settings", "--yes"], ["settings", "--plan", "x"], ["settings", "--yes", "--plan", "x", "--not-made", "x"], ["settings", "--yes", "--not-made"], ["nothing", "--yes", "--plan", "x"]):
            with self.subTest(args=args), self.assertRaises(SystemExit), open(os.devnull, "w", encoding="utf-8") as out:
                import contextlib

                with contextlib.redirect_stderr(out):
                    cli.build_parser().parse_args(["setup", "apply", *args])

    def test_one_command_at_a_time(self):
        """The lock of a command that was killed is gone with it. What only reads does not wait. What is in the file already is somebody else's."""
        lock = self.world.home / ".config" / "needs-human" / "setup.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text("a note of mine\n", encoding="utf-8")
        code = "import sys, time; from nhctl.setup.base import Tools\nwith Tools().alone(): print('in', flush=True); time.sleep(60)"
        other = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.PIPE, text=True)
        self.addCleanup(other.stdout.close)
        self.assertEqual(other.stdout.readline(), "in\n")
        options = ("settings", "--folder", self.world.folder, *self.ANSWERS)
        known, _out = self.plan(*options)
        for command in (("apply", *options, "--yes", "--plan", known), ("adopt", "board", "--id", "x", "--yes"), ("confirm", "views", "--yes"), ("app",), ("import-key", "x.pem")):
            with self.subTest(command=command[0]):
                code, out, err = self.nhctl("setup", *command)
                self.assertEqual((code, out, self.world.folder.exists()), (1, "", False))
                self.assertRegex(err, "Another command of setup has not ended yet, .*Nothing was changed. Run this again when that one has ended")
                self.assertNotIn("a note of mine", err)
        other.kill()
        other.wait()
        self.assertEqual(self.nhctl("setup", "apply", *options, "--yes", "--plan", known)[0], 0)
        self.assertEqual(lock.read_text(encoding="utf-8"), "a note of mine\n")

    def test_something_else_in_the_place_of_the_lock(self):
        lock, mine = self.world.home / ".config" / "needs-human" / "setup.lock", self.world.home / "mine"
        lock.parent.mkdir(parents=True, exist_ok=True)
        mine.write_text("a note of mine\n", encoding="utf-8")
        options = ("settings", "--folder", self.world.folder, *self.ANSWERS)
        known, _out = self.plan(*options)
        for name, make, remove in (("link", lambda: lock.symlink_to(mine), lock.unlink), ("link to nothing", lambda: lock.symlink_to(self.world.home / "none"), lock.unlink),
                                   ("folder", lock.mkdir, lock.rmdir), ("pipe", lambda: os.mkfifo(lock), lock.unlink)):
            with self.subTest(name=name):
                make()
                code, out, err = self.nhctl("setup", "apply", *options, "--yes", "--plan", known)
                self.assertEqual((code, out, self.world.folder.exists(), (self.world.home / "none").exists()), (1, "", False, False))
                self.assertRegex(err, f"{re.escape(str(lock))} .*Look what is there now. Nothing was changed")
                remove()
        os.link(mine, lock)
        self.assertEqual(self.nhctl("setup", "apply", *options, "--yes", "--plan", known)[0], 0)
        self.assertEqual(mine.read_text(encoding="utf-8"), "a note of mine\n")

    def test_folder_and_instance_together(self):
        _code, _out, err = self.nhctl("--instance", self.world.folder, "setup", "plan", "settings", "--folder", self.world.folder)
        self.assertIn("either --instance or --folder", err)

    def test_other_plan(self):
        known, _out = self.plan("settings", "--folder", self.world.folder, *self.ANSWERS)
        code, _out, err = self.nhctl("setup", "apply", "settings", "--folder", self.world.folder, *self.ANSWERS, "--set", "language=ko", "--yes", "--plan", known)
        self.assertEqual((code, self.world.folder.exists()), (1, False))
        self.assertIn("is not the plan", err)

    def test_step_of_every_key(self):
        """Every setting is given with --set or made by a step that exists."""
        from nhctl.setup.context import _FIELDS, MADE_BY

        self.assertEqual({key for key in MADE_BY if key not in config.SETTING_KEYS}, set())
        self.assertEqual(set(_FIELDS) - set(config.SETTING_KEYS), set())


if __name__ == "__main__":
    unittest.main()
