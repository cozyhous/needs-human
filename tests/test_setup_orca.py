"""`nhctl setup`: the watches, the skills, the rules and what is in Orca."""

import json
import os
import re
import shlex
import stat
import sys
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import config
from nhctl.setup import agents, orca

from tests.file_github import save
from tests.helpers import ago, labels_for, make_comment, make_issue
from tests.setup_orca import STATES, issue_entry, request_entry
from tests.setup_world import BEFORE, Killed, SetupCase

ROOT = Path(__file__).resolve().parent.parent
MANUALS = [ROOT / "docs" / "manual" / "en" / name for name in ("setup.md", "watches.md")]


class StepCase(SetupCase):
    """An installation up to `after`."""

    after = "installation"
    bot = True

    def setUp(self):
        super().setUp()
        self.install_until(self.after, self.bot)
        self.world.journal.clear()

    def confirm(self, what, *options, says=None):
        code, out, err = self.nhctl("setup", "confirm", what, *options, "--yes")
        self.assertEqual(code, 0 if says is None else 1, out + err)
        self.assertRegex(err, says or "^$")

    def adopt(self, what, known, says=None):
        code, out, err = self.nhctl("setup", "adopt", what, "--id", known, "--yes")
        self.assertEqual(code, 0 if says is None else 1, out + err)
        self.assertRegex(err, says or "^$")

    def forget(self, step, known, says=None, noted=None):
        code, out, err = self.nhctl("setup", "apply", step, "--not-made", known, "--yes")
        self.assertEqual(code, 1 if says else 0, out + err)
        self.assertRegex(err if says else out, says or noted or f"Orca does not have the automation {known} any more, so its ID was forgotten")
        return out

    def assert_person(self, step, says):
        report = self.report(step)
        self.assertEqual(report["state"], "for a person", report)
        self.assertRegex(" ".join(report["person"]), says)

    def assert_blocked(self, step, says):
        report = self.report(step)
        self.assertEqual(report["state"], "blocked", report)
        self.assertRegex(" ".join(report["facts"]), says)


class ElsewhereTest(StepCase):
    """These steps belong to the user of this Mac. They stop when the operator bot would work with something else than this command."""

    STEPS = ("watches", "skills", "rules", "bot", "connectors", "webhook", "automations", "trial")

    def test_link_of_another_checkout(self):
        link = self.world.home / ".local" / "bin" / "nhctl"
        link.unlink()
        link.symlink_to("/somewhere/else/bin/nhctl")
        for step in self.STEPS[:4]:
            self.assert_refused(step, says="does not lead to this checkout")

    def test_pointer_file_of_another_instance(self):
        (self.world.home / ".config" / "needs-human" / "instance").write_text("/somewhere/else\n", encoding="utf-8")
        before = self.snapshot()
        for step in self.STEPS:
            _code, out, _err = self.nhctl("--instance", self.world.folder, "setup", "plan", step)
            self.assertNotIn("plan\t", out)
            if step != "trial":
                self.assertRegex(out, "names /somewhere/else, not .*this step cannot be done here")
        self.assertEqual(self.snapshot(), before)

    def test_other_state_folder(self):
        with mock.patch.dict(os.environ, {config.STATE_DIR_ENV: str(self.world.home / "trial-state")}):
            self.assert_refused("watches", says=r"works with other values than the operator bot would: paths.state_dir is \S+/trial-state, there \S+/needs-human")


class WatchesTest(StepCase):
    def list_of(self, out):
        return [line.strip() for line in out.splitlines() if re.match(r"\s+#\d+ ", line)]

    def test_first_start(self):
        self.done("watches")
        self.assertEqual(self.settings()["watch"]["started"], "2030-01-31")
        self.assertEqual([what for what in self.world.journal if what.startswith("watch")], ["watch decision init", "watch request init", "watch decision check", "watch request check"])
        self.assertEqual(self.git("rev-parse", "HEAD"), self.world.main())

    def test_what_waits_is_shown_and_not_lost(self):
        comments = [{"id": 11, "key": "11@2030-01-30T09:00:00Z", "url": "u/11"}, {"id": 12, "key": "12@2030-01-30T09:30:00Z", "url": "u/12"}]
        self.world.waiting = {"decision": [issue_entry(4, comments=comments), issue_entry(5, "How long?", status="resolved", type="review", record={"comment_id": 0, "key": "", "decision": ""})],
                              "request": [request_entry(6)]}
        self.assert_person("watches", "Go through the list with the owner")
        known, out = self.plan("watches")
        self.assertIsNone(known)
        self.assertIn("2 issues would count as handled", out)
        self.assertEqual(self.list_of(out), [
            "#4 Which way? | decision, closed, decided, changed 2030-01-30T08:00:00Z | decision A (7@2030-01-30T08:00:00Z) | comment of the owner 11@2030-01-30T09:00:00Z u/11 | "
            "comment of the owner 12@2030-01-30T09:30:00Z u/12 | https://github.com/alice/inbox/issues/4",
            "#5 How long? | review, closed, resolved, changed 2030-01-30T08:00:00Z | no decision record | https://github.com/alice/inbox/issues/5",
            "#6 Make the report | request, open, ready, changed 2030-01-30T08:00:00Z | https://github.com/alice/inbox/issues/6",
        ])
        self.assertEqual(self.world.journal, [])
        known, out = self.plan("watches", "--restart-from-now")
        self.assertEqual(len(self.list_of(out)), 3, "the plan shows the list too")
        # An answer that comes in between is on the list of the next plan.
        self.world.waiting["decision"][0]["comments"].append({"id": 13, "key": "13@2030-01-31T08:59:00Z", "url": "u/13"})
        code, _out, err = self.nhctl("setup", "apply", "watches", "--restart-from-now", "--yes", "--plan", known)
        self.assertEqual((code, self.world.journal), (1, []), err)
        self.assertIn("is not the plan", err)
        self.assertIn("13@2030-01-31T08:59:00Z", self.done("watches", "--restart-from-now") + self.said[-4])
        self.assertEqual(self.state("watches"), "done")

    def test_something_comes_in_right_before_the_baseline(self):
        known, _out = self.plan("watches")
        self.world.meanwhile.append(("--expect", lambda: self.world.waiting["decision"].append(issue_entry(4))))
        code, _out, err = self.nhctl("setup", "apply", "watches", "--yes", "--plan", known)
        self.assertEqual((code, [what for what in self.world.journal if "record.json" not in what]), (1, []))
        self.assertIn("The list is another one now", err)
        self.assert_person("watches", "Go through the list")

    def test_folder_that_was_lost(self):
        self.done("watches")
        self.world.waiting = {"decision": [issue_entry(4)], "request": [request_entry(6)]}
        folder = self.world.settings_of("folders")()[2]
        self.assertEqual(self.state("watches"), "done", "what waits in a good state is not looked at")
        (folder / "decision" / "state.json").unlink()
        self.assert_person("watches", r"have started on 2030-01-31, so this state was lost. When there is a backup of \S+/decision, put it back first")
        before = (folder / "request" / "state.json").read_bytes()
        self.world.journal.clear()
        self.done("watches", "--restart-from-now")
        self.assertEqual([what for what in self.world.journal if "init" in what], ["watch decision init"])
        self.assertEqual((folder / "request" / "state.json").read_bytes(), before)
        self.assertEqual(self.settings()["watch"]["started"], "2030-01-31")

    def test_stop_before_the_first_check(self):
        """The date of the start is in the settings from before. The new baseline alone does not show that the watch can read everything."""
        self.done("watches")
        (self.world.settings_of("folders")()[2] / "decision" / "state.json").unlink()
        known, _out = self.plan("watches", "--restart-from-now")
        self.world.meanwhile.append(("nh_decision_impact.py check", lambda: setattr(self.world, "stop", (self.world.writes + 1, BEFORE))))
        with self.assertRaises(Killed):
            self.nhctl("setup", "apply", "watches", "--restart-from-now", "--yes", "--plan", known)
        self.world.stop = None
        self.assertEqual(self.state("watches"), "to do")
        self.assert_blocked("rules", "The watches have not read everything since their baseline was made. First: nhctl setup plan watches")
        self.world.journal.clear()
        self.done("watches")
        self.assertEqual([what for what in self.world.journal if what.startswith("watch")], ["watch decision check", "watch request check"])

    def test_list_that_does_not_go_further_back(self):
        self.world.waiting = {"decision": [issue_entry(4)], "request": [request_entry(6)]}
        facts = " ".join(self.report("watches")["facts"])
        self.assertIn("decision: only the newest 1000 issues are read, here and by the watch itself", facts)
        self.assertIn("request: only the newest 200 work requests are read, here and by the watch itself", facts)
        # An empty list does not say that nothing waits either.
        self.world.waiting = {"decision": [], "request": []}
        facts = " ".join(self.report("watches")["facts"])
        self.assertIn("decision: only the newest 1000 issues are read", facts)
        self.assertIn("request: only the newest 200 work requests are read", facts)
        self.done("watches")
        self.assertNotIn("newest", " ".join(self.report("watches")["facts"]))

    def test_damaged_state(self):
        self.done("watches")
        path = self.world.settings_of("folders")()[2] / "request" / "state.json"
        path.write_text("{", encoding="utf-8")
        self.assert_person("watches", r"There may be an older copy of \S+/request/state.json")
        self.done("watches", "--restart-from-now")

    def test_watch_that_cannot_read(self):
        self.world.read_error = "decision"
        self.assert_refused("watches", says="cannot tell what it would count as handled: .*HTTP 502")
        self.world.read_error = None
        known, _out = self.plan("watches")
        self.world.meanwhile.append(("nh_decision_impact.py check", lambda: setattr(self.world, "read_error", "decision")))
        code, _out, err = self.nhctl("setup", "apply", "watches", "--yes", "--plan", known)
        self.assertEqual(code, 1)
        self.assertIn("The watch decision could not read everything: 1 failed reads in a row", err)
        self.assertNotIn("started", self.settings().get("watch") or {})
        self.world.read_error = None
        self.done("watches")

    def test_baselines_made_by_hand(self):
        folder = self.world.settings_of("folders")()[2]
        for name in ("decision", "request"):
            (folder / name).mkdir(parents=True)
            (folder / name / "state.json").write_text(json.dumps({**STATES[name], "mine": 1}), encoding="utf-8")
        self.world.waiting["decision"].append(issue_entry(4))
        self.done("watches")
        self.assertEqual([what for what in self.world.journal if "init" in what], [])
        self.assertIn('"mine": 1', (folder / "decision" / "state.json").read_text(encoding="utf-8"))


class FoldersTest(SetupCase):
    def test_three_folders(self):
        there = {name: self.world.home / "places" / name for name in ("state", "hourly", "watch")}
        self.ANSWERS = (*SetupCase.ANSWERS, *(text for name, path in there.items() for text in ("--set", f"paths.{name}_dir={path}")))
        self.install_until("trial")
        self.assertEqual(sorted(str(path.relative_to(there["watch"])) for path in there["watch"].rglob("state.json")), ["decision/state.json", "question/state.json", "request/state.json"])
        self.assertTrue((there["state"] / "setup" / "trial.json").exists())
        self.assertFalse((self.world.home / ".local" / "state").exists())


class RealWatchTest(StepCase):
    """The real scripts, with the issues in a file instead of on GitHub."""

    def setUp(self):
        super().setUp()
        self.store = self.base / "store.json"
        nhctl = self.base / "nhctl"
        nhctl.write_text(f"""#!/bin/sh
export NHCTL_NO_UPDATE_CHECK=1 NHCTL_PYTHON="{sys.executable}"
if [ "$1" = config ]; then NHCTL_INSTANCE_DIR="{self.world.folder}" exec "{ROOT}/bin/nhctl" "$@"; fi
# tests/__init__.py keeps the home folder and the instance that NHCTL_INSTANCE_DIR names closed, as those of the user.
unset NHCTL_INSTANCE_DIR
cd "{ROOT}" && HOME="{self.base}/nobody" TEST_INSTANCE_DIR="{self.world.folder}" exec "{sys.executable}" -m tests.file_github "{self.store}" "{self.base}/state" "$@"
""", encoding="utf-8")
        nhctl.chmod(0o755)
        (self.base / "nobody").mkdir()
        tools = self.world.tools()

        def watch(name, args):
            script = {"decision": "nh_decision_impact.py", "request": "nh_request_watch.py"}[name]
            env = {**tools.environment(plain=True), "NH_NHCTL": str(nhctl)}
            with mock.patch.object(type(tools), "environment", lambda self, plain=False: env):
                return super(type(tools), tools).run(["/usr/bin/python3", "-I", str(ROOT / "skills/needs-human-operator/scripts" / script), *args], timeout=120)

        self.world.watch = watch

    def test_from_the_list_to_the_check(self):
        with mock.patch.dict(os.environ, {"NHCTL_INSTANCE_DIR": str(self.world.folder)}):
            config.reset_instance()
            request = make_issue(3, labels_for("request", "ready"), body="x", author="alice")
            decision = make_issue(4, labels_for("decision", "decided"), "closed", "completed", body="x")
            answer = make_comment(41, "alice", "Decision: A", ago(hours=5))
            later = [make_comment(42, "alice", "And what about B?", ago(hours=4)), make_comment(43, "alice", "Or C?", ago(hours=3))]
            save(self.store, [request, decision], {4: [answer, *later]})
        known, out = self.plan("watches")
        self.assertIsNone(known, out)
        self.assertRegex(out, r"#4 .*decision A .*comment of the owner 42@.*comment of the owner 43@")
        self.assertRegex(out, r"#3 .*request, open, ready")
        self.done("watches", "--restart-from-now")
        folder = self.world.settings_of("folders")()[2]
        changes = json.loads((folder / "request" / "changes.json").read_text(encoding="utf-8"))
        self.assertEqual((changes["changes"], changes["errors"]), ([], []), "the check afterwards has nothing new")
        self.assertEqual(self.state("watches"), "done")


class SkillsTest(StepCase):
    def links(self):
        return {str(path.relative_to(self.world.home)): os.readlink(path) for folder in (".agents", ".claude") for path in (self.world.home / folder).glob("skills/*") if path.is_symlink()}

    def test_links(self):
        self.done("skills")
        agents_dir = self.world.home / ".agents" / "skills"
        for name in ("needs-human-agent", "needs-human-operator"):
            self.assertEqual((self.links()[f".agents/skills/{name}"], self.links()[f".claude/skills/{name}"]), (str(ROOT / "skills" / name), str(agents_dir / name)))
        before = self.links()
        (agents_dir / "needs-human-agent").unlink()
        self.assertEqual(self.state("skills"), "to do")
        self.done("skills")
        self.assertEqual(self.links(), before)

    def test_link_of_another_installation(self):
        """It may be in use, so no plan offers to take it over."""
        self.done("skills")
        link = self.world.home / ".agents" / "skills" / "needs-human-agent"
        link.unlink()
        link.symlink_to("/another/needs-human/skills/needs-human-agent")
        before = self.links()
        self.assert_refused("skills", says="leads to /another/needs-human/skills/needs-human-agent, not to .*\n.*It may belong to another installation")
        self.assertEqual(self.links(), before)

    def test_link_or_folder_of_somebody_else(self):
        folder = self.world.home / ".agents" / "skills"
        mine = self.world.home / "mine" / "skills" / "needs-human-agent"
        mine.mkdir(parents=True)
        folder.mkdir(parents=True)
        (folder / mine.name).symlink_to(mine)
        (folder / "needs-human-operator").symlink_to("/a/long/way" * 40)
        # Every link is named to the end, with what to do about it.
        for name in (mine.name, "needs-human-operator"):
            self.assert_refused("skills", says=f"/{name} leads to .*so it was left alone.*\n.*rm \"{folder / name}\"")
        (folder / "needs-human-operator").unlink()
        (folder / mine.name).unlink()
        (folder / mine.name).mkdir()
        self.assert_refused("skills", says="is a file or folder, not a link, so it was left alone")

    def test_link_that_appears_after_the_plan(self):
        folder = self.world.home / ".claude" / "skills"
        folder.mkdir(parents=True)
        self.assert_stops("skills", says="leads to /gone/skills/needs-human-agent, not to .*so it was left alone", change=lambda: (folder / "needs-human-agent").symlink_to("/gone/skills/needs-human-agent"))


class RulesTest(StepCase):
    after = "skills"

    def setUp(self):
        super().setUp()
        self.path = self.world.home / ".agents" / "AGENTS.md"

    def choose(self, *paths):
        self.done("settings", "--set", f"paths.rules_files={':'.join(str(path) for path in paths or (self.path,))}")

    def write(self, text, path=None):
        path = path or self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())

    def section(self, path=None):
        text = (path or self.path).read_bytes().decode()
        return text[text.index("<!-- needs-human rules: alice/inbox -->"):text.index("<!-- end of needs-human rules: alice/inbox -->")]

    def test_a_person_chooses_the_file(self):
        self.assert_person("rules", r"paths.rules_files=<absolute path>")
        self.choose()
        self.done("rules")
        self.assertIn(f"the project app (in `{self.project_folder}` and below)", self.section())
        self.assertNotIn("{{", self.section())
        self.assertNotIn("There is no operator bot here", self.section())

    def test_who_updates_the_tool(self):
        """Another choice for the updates of the tool means another section. The default needs none."""
        self.choose()
        self.done("rules")
        usual = self.section()
        self.assertIn("The operator bot updates both every hour", usual)
        self.done("settings", "--set", "update.automatic=true")
        self.assertRegex(self.nhctl("setup", "status", "rules")[1], r"(?m)^rules\tdone")
        self.done("settings", "--set", "update.automatic=false")
        self.assertNotRegex(self.nhctl("setup", "status", "rules")[1], r"(?m)^rules\tdone")
        self.done("rules")
        self.assertIn("It updates nhctl only when the owner says so", self.section())
        self.done("settings", "--unset", "update.automatic")
        self.done("rules")
        self.assertEqual(self.section(), usual)

    def test_plan_shows_the_whole_text_of_a_new_file(self):
        self.choose()
        _known, out = self.plan("rules")
        self.assertFalse(self.path.exists())
        self.done("rules")
        added = [line.strip()[1:] for line in out.splitlines() if line.strip().startswith("+")]
        self.assertEqual(added, [line.rstrip() for line in self.path.read_text(encoding="utf-8").splitlines()])
        self.assertNotIn("SHA-256", out)

    def test_the_section_cannot_be_left_out(self):
        self.assertNotIn("rules_left_out", self.nhctl("setup", "status", "rules")[1])
        self.assert_refused("settings", "--set", "rules_left_out=true", says="with an operator bot, the section for the agents cannot be left out")
        path = self.world.folder / "config" / "instance.yaml"
        path.write_text(path.read_text(encoding="utf-8") + "\nrules_left_out: true\n", encoding="utf-8")
        self.assertEqual(self.state("rules"), "blocked", "somebody has written it by hand")

    def test_section_as_the_manual_makes_it(self):
        self.choose()
        self.done("rules")
        scope = f"the project app (in `{self.project_folder}` and below)"
        shown = self.world.run_nhctl(["config", "render", ROOT / "skills/needs-human-operator/templates/agents-md-section.md", "--set", f"SCOPE={scope}"])
        self.assertEqual(self.section(), f"<!-- needs-human rules: alice/inbox -->\n{shown.out.strip()}\n")

    def test_the_rest_of_the_file_stays(self):
        for before, between in (("# Mine\n\n- one\n", "\n"), ("# Mine\n\n- one", "\n\n"), ("", ""), ("# Mine\r\n- one\r\n", "\r\n")):
            with self.subTest(before=before):
                self.write(before)
                os.chmod(self.path, 0o640)
                self.choose() if not self.settings().get("paths", {}).get("rules_files") else None
                self.done("rules")
                text = self.path.read_bytes().decode()
                self.assertTrue(text.startswith(before + between + "<!-- needs-human rules: alice/inbox -->"), text[:200])
                self.assertEqual(text.count("\n"), text.count("\r\n") or text.count("\n"), "one kind of line ends")
                self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)
                copies = sorted((self.world.settings_of("state_dir") or self.world.settings_of("folders")()[0]).glob("setup/backup/*AGENTS.md"))
                self.assertEqual((copies[-1].read_bytes().decode(), stat.S_IMODE(copies[-1].stat().st_mode)), (before, 0o600))
                # An older section is replaced where it stands.
                self.write(text.replace("Decision", "Choice") + "## After\n")
                self.world.later()
                self.done("rules")
                self.assertEqual(self.path.read_bytes().decode(), text + "## After\n")

    def test_new_project(self):
        self.choose()
        self.done("rules")
        other = self.world.home / "work" / "shop"
        other.mkdir()
        self.done("project", "--key", "shop", "--name", "Shop", "--folder", other, "--orca-repo", "shop", "--terminal-title", "shop-main")
        _known, out = self.plan("rules")
        self.assertIn("has an older section", out)
        self.assertRegex(out, r"\+.*the project shop \(in `\S+/work/shop` and below\)")
        self.done("rules")
        self.assertEqual(self.path.read_text(encoding="utf-8").count("<!-- needs-human rules"), 1)

    def test_link_and_two_names_for_one_file(self):
        shared, linked, other = (self.world.home / name for name in ("shared.md", ".claude/CLAUDE.md", ".codex/AGENTS.md"))
        self.write("mine\n", shared)
        linked.parent.mkdir(exist_ok=True)
        linked.symlink_to(shared)
        self.choose(linked, shared, other)
        known, out = self.plan("rules")
        self.assertEqual(re.findall(r"(?m)^\d\. (.*)$", out), [str(shared), str(other)])
        self.done("rules")
        self.assertTrue(linked.is_symlink())
        self.assertEqual(self.section(shared), self.section(other))

    def test_what_a_person_has_to_put_right(self):
        self.choose()
        start, end = "<!-- needs-human rules: alice/inbox -->\n", "<!-- end of needs-human rules: alice/inbox -->\n"
        for text, says in (
            (f"{start}x\n", r"are not one pair \(1 at its start, 0 at its end\)"),
            (f"{end}{start}", "are not one pair"),
            (f"{start}x\n{end}{start}y\n{end}", r"\(2 at its start, 2 at its end\)"),
            (f"{start}x\n{end}".replace("alice/inbox", "bob/questions"), r"has the section of another instance \(bob/questions\)"),
            ("# Mine\n\n## needs-human (alice/inbox)\n- x\n", r'without the marks of setup: "## needs-human \(alice/inbox\)"'),
            (f"## needs-human\n- x\n{start}x\n{end}", "without the marks of setup"),
            ("  ## needs-human (alice/inbox)\n- x\n", "without the marks of setup"),
            ("\ufeff## needs-human (alice/inbox)\n- x\n", "without the marks of setup.*When it is a note of your own"),
        ):
            with self.subTest(text=text):
                self.write(text)
                self.assert_refused("rules", says=says)
        self.path.write_bytes(b"\xff\xfe\x00")
        self.assert_refused("rules", says="cannot be read as text")
        self.path.unlink()
        self.path.mkdir()
        self.assert_refused("rules", says="is no file")

    def test_change_after_the_plan(self):
        self.write("mine\n")
        self.choose()
        self.done("rules")
        good = self.path.read_text(encoding="utf-8")
        self.write(good.replace("Decision", "Choice"))
        self.assert_stops("rules", says="is not the plan", change=lambda: self.write(good.replace("Decision", "Question")))
        real = type(self.world.tools()).write
        for other in ("backup", "record.json"):
            with self.subTest(after=other):
                self.write("mine\n")
                known, _out = self.plan("rules")
                seen = []

                def write(tools, path, content, mode=0o644, new=False, other=other, seen=seen):
                    real(tools, path, content, mode, new)
                    if other in str(path):
                        seen.append(path)
                        self.write("mine\nand more\n")

                with mock.patch.object(type(self.world.tools()), "write", write):
                    code, _out, err = self.nhctl("setup", "apply", "rules", "--yes", "--plan", known)
                self.assertTrue(seen)
                self.assertEqual((code, self.path.read_text(encoding="utf-8")), (1, "mine\nand more\n"))
                self.assertIn("was changed since the plan was made", err)
                self.world.pass_time()

    def test_plan_with_instance_shows_the_text_as_it_will_be(self):
        """--instance is added to commands, and not to what goes into the file."""
        self.path = self.world.home / "nhctl setup notes" / "AGENTS.md"
        self.write("mine\n")
        self.choose()
        self.done("rules")
        self.write(self.path.read_text(encoding="utf-8").replace("`nhctl whoami`", "`nhctl setup status`"))
        _code, out, _err = self.nhctl("--instance", self.world.folder, "setup", "plan", "rules")
        self.assertRegex(out, r"(?m)^ +-.*`nhctl setup status`")
        self.assertIn(f"1. {self.path}\n", out)
        known = out.split("plan\t")[1].split("\n")[0]
        shown = [out, self.nhctl("--instance", self.world.folder, "setup", "status", "rules", "--json")[1],
                 self.nhctl("--instance", self.world.folder, "setup", "apply", "rules", "--yes", "--plan", known)[1]]
        for text in shown:
            self.assertIn(str(self.path), text)
            self.assertNotIn("setup notes", text.replace(str(self.path), ""))


class RulesWithoutBotTest(StepCase):
    after, bot = "skills", False

    def test_section_without_a_bot(self):
        path = self.world.home / "rules.md"
        self.done("settings", "--set", f"paths.rules_files={path}")
        self.done("rules")
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertRegex(lines[1], "^## .*needs-human")
        self.assertEqual(lines[3], agents.NO_BOT)
        for step in ("watches", "bot", "connectors", "webhook", "automations", "trial"):
            self.assertEqual(self.state(step), "left out")
        code, _out, _err = self.nhctl("setup", "status")
        self.assertEqual(code, 0, "everything is done")

    def test_left_out(self):
        self.assert_person("rules", r"--set rules_left_out=true")
        self.assertEqual(self.nhctl("setup", "status")[0], 1, "nobody has decided")
        self.done("settings", "--set", "rules_left_out=true")
        self.assertIs(self.settings()["rules_left_out"], True)
        self.assertEqual(self.state("rules"), "left out")
        code, out, _err = self.nhctl("setup", "status")
        self.assertEqual(code, 0, out)
        self.assertIn("--unset rules_left_out", self.nhctl("setup", "status", "rules")[1])
        self.assert_refused("settings", "--set", f"paths.rules_files={self.world.home / 'rules.md'}", says="add --unset rules_left_out to the same command")
        self.assert_refused("settings", "--set", "operator.bot=Operator", says="--unset rules_left_out in the same command")
        self.done("settings", "--unset", "rules_left_out")
        self.assertNotIn("rules_left_out", self.settings())
        self.assertEqual(self.state("rules"), "for a person")

    def test_left_out_while_a_file_has_the_section(self):
        path = self.world.home / "rules.md"
        self.done("settings", "--set", f"paths.rules_files={path}")
        self.done("rules")
        for options in ((), ("--unset", "paths.rules_files")):
            with self.subTest(options=options):
                self.done("settings", "--set", "rules_left_out=true", *options)
                report = self.report("rules")
                self.assertEqual(report["state"], "for a person")
                self.assertIn(f"{path} seems to have the section still", json.dumps(report))
        path.write_text("# Mine\n\n## My notes on needs-human\n", encoding="utf-8")
        self.assertEqual(self.state("rules"), "left out", "a heading of the owner is not the section")

    def test_left_out_while_a_usual_file_has_the_section(self):
        self.done("settings", "--set", "rules_left_out=true")
        path = self.world.home / ".claude" / "CLAUDE.md"
        path.parent.mkdir(exist_ok=True)
        start, end = "<!-- needs-human rules: {} -->\n", "<!-- end of needs-human rules: {} -->\n"
        mine, other = "alice/inbox", "alice/other"
        for text, says in ((start.format(mine) + "x\n" + end.format(mine), "delete everything from the line"), ("\ufeff" + start.format(mine) + "x\n" + end.format(mine), "delete everything from the line"),
                           (start.format(mine) + "x\n", "1 at its start, 0 at its end"), (end.format(mine) + start.format(mine), "not one pair"),
                           ("## needs-human (alice/inbox)\n", "look at the part"), ("  ## needs-human (alice/inbox)\n", "look at the part"), ("\ufeff## needs-human (alice/inbox)\n", "look at the part"),
                           ("## My notes on needs-human (alice/inbox)\n", "When it is a note of your own"),
                           (start.format(other) + "x\n" + end.format(other), None), ("    ## needs-human (alice/inbox)\n", None), ("## My notes on needs-human\n", None), ("", None)):
            with self.subTest(text=text):
                path.write_text(text, encoding="utf-8")
                report = self.report("rules")
                self.assertEqual(report["state"], "for a person" if says else "left out")
                self.assertIn(says or "", " ".join(report["person"]))

    def test_left_out_after_the_file_was_written_by_an_older_version(self):
        """Its notes do not name the file. The settings do, until they are changed."""
        path, other = self.world.home / "rules.md", self.world.home / "other.md"
        for options in (("--unset", "paths.rules_files"), ("--set", f"paths.rules_files={other}")):
            with self.subTest(options=options):
                self.done("settings", "--set", f"paths.rules_files={path}")
                self.done("rules")
                notes = self.world.home / ".local" / "state" / "needs-human" / "setup" / "record.json"
                data = json.loads(notes.read_text(encoding="utf-8"))
                del data["rules"]
                notes.write_text(json.dumps(data), encoding="utf-8")
                self.done("settings", *options)
                self.done("settings", "--set", "rules_left_out=true")
                self.assertIn(str(path), " ".join(self.report("rules")["person"]))
                path.unlink()
                self.assertEqual(self.state("rules"), "left out")
                self.done("settings", "--unset", "rules_left_out")

    def test_left_out_while_a_file_cannot_be_read(self):
        """Its section may still be there, so it stays on the list."""
        if os.geteuid() == 0:
            self.skipTest("root reads every file")
        folder = self.world.home / "mine"
        folder.mkdir()
        path = folder / "rules.md"
        self.done("settings", "--set", f"paths.rules_files={path}")
        self.done("rules")
        notes = self.world.home / ".local" / "state" / "needs-human" / "setup" / "record.json"
        kept = {**json.loads(notes.read_text(encoding="utf-8")), "rules": {}}
        for closed, mode in ((path, 0o600), (folder, 0o700)):
            for change in ((), ("--unset", "paths.rules_files")):
                with self.subTest(closed=closed.name, change=change):
                    notes.write_text(json.dumps(kept), encoding="utf-8")
                    self.done("settings", "--set", "rules_left_out=true")
                    os.chmod(closed, 0)
                    self.addCleanup(lambda closed=closed, mode=mode: closed.exists() and os.chmod(closed, mode))
                    self.done("settings", *change) if change else None
                    report = self.report("rules")
                    os.chmod(closed, mode)
                    self.assertEqual(report["state"], "for a person")
                    self.assertIn(f"{path} cannot be read", " ".join(report["person"]))
                    self.assertIn("delete everything from the line", " ".join(self.report("rules")["person"]))
                    self.done("settings", "--unset", "rules_left_out")
                    self.done("settings", "--set", f"paths.rules_files={path}") if change else None

    def test_left_out_while_a_file_is_no_utf8(self):
        path, usual = self.world.home / "rules.md", self.world.home / ".codex" / "AGENTS.md"
        self.done("settings", "--set", f"paths.rules_files={path}")
        self.done("rules")
        text = path.read_text(encoding="utf-8")
        notes = self.world.home / ".local" / "state" / "needs-human" / "setup" / "record.json"
        notes.write_text(json.dumps({**json.loads(notes.read_text(encoding="utf-8")), "rules": {}}), encoding="utf-8")
        path.write_text(text, encoding="utf-16")
        self.done("settings", "--set", "rules_left_out=true", "--unset", "paths.rules_files")
        self.assertIn(f"{path} is no text in UTF-8", " ".join(self.report("rules")["person"]))
        path.write_text(text, encoding="utf-8")
        self.assertIn(f"{path} seems to have the section", " ".join(self.report("rules")["person"]))
        path.unlink()
        usual.parent.mkdir(exist_ok=True)
        for encoding, says in (("utf-16", "is no text in UTF-8"), ("utf-16-le", "is no text in UTF-8"), ("utf-32", "is no text in UTF-8"), ("utf-8-sig", "seems to have the section")):
            with self.subTest(encoding=encoding):
                usual.write_text(text, encoding=encoding)
                self.assertIn(f"{usual} {says}", " ".join(self.report("rules")["person"]))
        usual.write_bytes(text.encode() + b"\xff")
        self.assertIn("delete everything from the line", " ".join(self.report("rules")["person"]))
        usual.write_text("# Mine\n", encoding="utf-8")
        self.assertEqual(self.state("rules"), "left out")

    def test_left_out_when_the_file_became_a_folder(self):
        path = self.world.home / "rules.md"
        self.done("settings", "--set", f"paths.rules_files={path}")
        self.done("rules")
        path.unlink()
        path.mkdir()
        self.assertEqual(self.state("rules"), "blocked", "it is still the file for the section")
        self.done("settings", "--set", "rules_left_out=true", "--unset", "paths.rules_files")
        self.assertEqual(self.state("rules"), "left out")

    def test_health(self):
        code, out, err = self.nhctl("setup", "health")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("no operator bot", out)
        self.assertNotIn("Everything was read", out)

    def test_forms_follow_the_bot(self):
        """All five forms, in both directions."""
        folder = self.world.folder / ".github" / "ISSUE_TEMPLATE"
        names = {f"{name}.yml" for name in ("approval", "decision", "discussion", "request", "review")}

        def texts() -> dict:
            return {path.name: path.read_text(encoding="utf-8") for path in folder.iterdir()}

        without = texts()
        self.assertEqual({name for name, text in without.items() if "`board sync`" in text}, names)
        self.assertEqual({name for name, text in without.items() if "operator bot" in text}, set())
        for options, named, not_named in ((("--set", "operator.bot=Operator", "--set", "timezone=Europe/Berlin"), "operator bot", "`board sync`"),
                                          (("--unset", "operator.bot"), "`board sync`", "operator bot")):
            with self.subTest(options=options):
                before = texts()
                self.done("settings", *options)
                self.assertEqual(self.state("forms"), "to do")
                _known, out = self.plan("forms")
                self.assertEqual({name for name in before if f"ISSUE_TEMPLATE/{name}" in out}, names)
                self.done("forms")
                after = texts()
                self.assertEqual({name for name in after if after[name] != before[name]}, names)
                self.assertEqual({name for name, text in after.items() if named in text}, names)
                self.assertEqual({name for name, text in after.items() if not_named in text}, set())
                self.assertEqual(self.state("forms"), "done")
        self.assertEqual(texts(), without)


class BotTest(StepCase):
    after = "rules"

    def test_bot_that_a_person_makes(self):
        self.assert_person("bot", "make a bot with the name Operator")
        self.assert_blocked("webhook", "First: nhctl setup plan bot")
        made = self.world.add_bot()
        self.world.add_bot("Other")
        self.done("bot")
        made["name"] = "Prism"
        self.assert_person("bot", "--set operator.bot=Prism")
        self.assert_blocked("automations", "is gone or has another name")
        made.update(name="Operator", paused=True)
        self.assert_person("bot", "is paused")
        self.world.bots.remove(made)
        self.world.add_bot()
        self.assert_blocked("bot", "Orca has no bot with the ID bot_.* any more.*adopt bot --id")
        self.adopt("bot", self.world.bots[-1]["id"])
        self.assertEqual(self.state("bot"), "done")

    def test_two_bots_with_the_name(self):
        first, second = self.world.add_bot(), self.world.add_bot()
        self.assert_refused("bot", says=f"2 bots with the name Operator: {first['id']}, {second['id']}")
        self.adopt("bot", "bot_0", says="Orca has no bot with the ID bot_0")
        self.adopt("bot", self.world.add_bot("Other")["id"], says="This bot is called Other")
        self.adopt("bot", second["id"])
        self.assertEqual(self.state("bot"), "done")

    def test_bot_that_is_replaced_after_the_plan(self):
        self.world.add_bot()
        known, _out = self.plan("bot")
        self.world.bots.clear()
        self.world.add_bot()
        code, _out, err = self.nhctl("setup", "apply", "bot", "--yes", "--plan", known)
        self.assertEqual(code, 1)
        self.assertIn("is not the plan", err)

    def test_orca_that_does_not_run(self):
        self.world.running = False
        report = self.report("bot")
        self.assertEqual(report["state"], "unknown")
        self.assertIn("orca bot list gave no answer. Is Orca running?", report["facts"][0])


class WebhookTest(StepCase):
    after = "bot"

    def make(self):
        code, out = self.apply("webhook")
        self.assertRegex(out, r"(?m)^webhook\tfor a person")
        return self.world.automation("webhook")

    def test_connection_by_a_person(self):
        found = self.make()
        self.assertEqual((found["enabled"], found["name"], found["bot"]["runsIn"], found["bot"]["resultsTo"]), (False, "needs-human owner activity (webhook)", "new", "chat"))
        self.assertEqual(found["on"][0]["where"][1:], [{"path": "body.sender.login", "op": "=", "values": ["alice"]}, {"path": "body.repository.full_name", "op": "=", "values": ["alice/inbox"]}])
        self.assert_person("webhook", r"click Copy URL. The address is a secret: paste it only on https://github.com/settings/apps/alice-needs-human, General, Webhook URL.*check Issues and Issue comment")
        app, = self.world.apps.values()
        app["events"] = ["issues"]
        self.confirm("webhook", says="not subscribed to issue_comment yet")
        self.world.connect()
        self.confirm("webhook")
        self.assertEqual(self.state("webhook"), "done")
        self.assertIn("off", self.report("webhook")["facts"][0])
        # Later somebody takes an event away, or Orca gives the automation another address.
        app["events"] = ["issue_comment"]
        self.assert_person("webhook", "check Issues and Issue comment")
        app["events"] = ["issue_comment", "issues"]
        self.assertEqual(self.state("webhook"), "done")
        found["on"][0]["id"] = "hook_new"
        self.assert_person("webhook", "click Copy URL")

    def test_confirmation_without_an_automation(self):
        self.confirm("webhook", says="no automation for the webhook yet")

    def test_name_that_is_taken(self):
        self.make()
        other = self.world.automations[0]
        self.world.runs.clear()
        for known in ("webhook", None):
            with self.subTest(known=known):
                record = self.world.settings_of("folders")()[0] / "setup" / "record.json"
                data = json.loads(record.read_text(encoding="utf-8"))
                data["ids"].pop("webhook", None)
                record.write_text(json.dumps(data), encoding="utf-8")
                self.assert_refused("webhook", says=f"has an automation \"{re.escape(other['name'])}\" already: {other['id']}. Setup did not make it")
        self.adopt("webhook", "auto_0", says="no automation with the ID auto_0")
        bot = other["bot"]["botId"]
        other["bot"]["botId"] = "bot_other"
        self.adopt("webhook", other["id"], says="does not run as Operator")
        other["bot"]["botId"] = bot
        self.adopt("webhook", other["id"])
        self.adopt("hourly", other["id"], says="is the automation for webhook already")
        self.assertEqual(self.state("webhook"), "for a person")
        self.assertEqual(len(self.world.automations), 1)

    def test_prefix(self):
        self.done("settings", "--set", "operator.automation_prefix=[trial]")
        self.make()
        self.assertEqual(self.world.automations[0]["name"], "[trial] needs-human owner activity (webhook)")

    def test_fields_that_somebody_changed(self):
        self.make()
        self.world.connect()
        self.confirm("webhook")
        good = json.loads(json.dumps(self.world.automations[0]))
        for change in ({"prompt": "do something else"}, {"name": "mine"}, {"bot": {**good["bot"], "resultsTo": "thread"}}, {"on": [{**good["on"][0], "where": good["on"][0]["where"][:1]}]},
                       {"on": [{**good["on"][0], "pick": ["headers"]}]}, {"on": [good["on"][0], {**good["on"][0], "event": "other"}]}):
            for on in (False, True):
                with self.subTest(change=list(change), on=on):
                    self.world.automations[0].update(json.loads(json.dumps({**good, "enabled": on, **change})))
                    _known, out = self.plan("webhook")
                    self.assertIn("it is on, and stays on" if on else "it is off, and stays off", out)
                    self.apply("webhook")
                    found = json.loads(json.dumps(self.world.automations[0]))
                    # An event that changes gets another hook, so the address has to be pasted again.
                    self.assertEqual(self.state("webhook"), "for a person" if "on" in change else "done")
                    for item in (found, good):
                        item["on"][0].pop("id", None)
                    self.assertEqual(found, {**good, "enabled": on})
                    good["on"][0]["id"] = self.world.connected
        self.assertEqual(len(self.world.automations), 1)

    def test_new_name_that_is_taken(self):
        """Two automations with one name: nobody could tell in Orca which one to turn off."""
        self.make()
        found = self.world.automations[0]
        self.done("settings", "--set", "operator.automation_prefix=[trial]")
        twin = {**json.loads(json.dumps(found)), "id": "auto_7", "name": "[trial] needs-human owner activity (webhook)"}
        self.assert_stops("webhook", says=f"already: auto_7. .*The one of this instance is {found['id']}, and it keeps its name for now", change=lambda: self.world.automations.append(twin), late=True)
        self.assert_refused("webhook", says="Rename or delete the other one in Orca")
        self.world.automations.remove(twin)
        self.apply("webhook")
        self.assertEqual(found["name"], twin["name"])

    def test_two_with_the_name(self):
        """The address of the other one would send the issues somewhere else, and a person sees only the names."""
        found = self.make()
        self.assert_person("webhook", f"of the bot Operator \\(ID {found['id']}\\) and click Copy URL")
        twin = {**json.loads(json.dumps(found)), "id": "auto_7"}
        self.world.connect()
        self.world.automations.append(twin)
        self.assert_refused("webhook", says=f"already: auto_7. .*The one of this instance is {found['id']}.*Rename or delete the other one in Orca")
        self.confirm("webhook", says="already: auto_7")
        twin["name"] = "mine"
        bot = found["bot"]["botId"]
        found["bot"]["botId"] = "bot_other"
        self.confirm("webhook", says=f"The automation {found['id']} does not run as Operator any more.*Nothing was noted")
        found["bot"]["botId"] = bot
        self.confirm("webhook")
        self.assertEqual(self.state("webhook"), "done")

    def test_change_after_the_plan(self):
        self.make()
        found = self.world.automations[0]
        found["prompt"] = "x"
        self.assert_stops("webhook", says="is not the plan", change=lambda: found.update(prompt="y"))

    def test_automation_that_is_gone(self):
        self.make()
        found = self.world.automations.pop()
        self.assert_refused("webhook", says=f"no automation with the ID {found['id']} any more.*nhctl setup apply webhook --not-made {found['id']} --yes")
        other = {**found, "id": "auto_other", "bot": {**found["bot"], "botId": "bot_other"}}
        self.world.automations.append({**other, "id": found["id"]})
        self.assert_refused("webhook", says="does not run as Operator any more")
        self.forget("webhook", found["id"], says=f"does not say that {found['id']} is missing, so nothing was forgotten")

    def test_automation_that_somebody_deleted_on_purpose(self):
        """Setup makes a new one, or takes over the one that a person has made instead."""
        for adopted in (False, True):
            with self.subTest(adopted=adopted):
                self.setUp()
                self.make()
                gone = self.world.automations.pop()
                self.forget("webhook", "auto_0", says="does not say that auto_0 is missing")
                self.forget("webhook", gone["id"])
                if adopted:
                    self.world.automations.append({**gone, "id": "auto_new"})
                    self.adopt("webhook", "auto_new")
                    self.assertIsNone(self.plan("webhook")[0])
                else:
                    self.make()
                self.assertEqual(len(self.world.automations), 1)
                self.assert_person("webhook", "click Copy URL")

    def test_name_that_is_taken_right_before(self):
        """Orca takes the name of a bot, not its ID. And an automation of the same name is of somebody else."""
        twin = {"id": "auto_7", "name": "needs-human owner activity (webhook)", "enabled": True, "bot": {"botId": "bot_7"}}
        for change, says in ((lambda: self.world.bots.append({**self.world.bots[0], "id": "bot_7"}), "Orca has these bots with the name Operator: bot_.*, bot_7.*Nothing was made"),
                             (lambda: self.world.automations.append(twin), 'Orca has an automation "needs-human owner activity .webhook." already: auto_7. Setup did not make it')):
            with self.subTest(says=says):
                self.setUp()
                self.assert_stops("webhook", says=says, change=change, late=True)

    def test_automation_that_runs_as_another_bot(self):
        """Orca took the name of the bot for another one after all. Setup turns it off and does not use it."""
        def create(words, given, real=self.world._create):
            result = real(words, given)
            self.world.automations[-1].update(enabled=True, bot={**self.world.automations[-1]["bot"], "botId": "bot_7"})
            return result

        real, self.world._create = self.world._create, create
        code, out = self.apply("webhook")
        self.assertEqual((code, self.world.automations[0]["enabled"]), (1, False))
        self.assertRegex(out, "runs as another bot than Operator .*It is not used. Delete it in Orca, then plan again: nhctl setup plan webhook")
        self.world._create = real
        self.assert_refused("webhook", says="runs as another bot than Operator")
        self.world.automations.clear()
        mark = re.search(r"--not-made (\S+) --yes", self.plan("webhook")[1]).group(1)
        self.forget("webhook", mark, noted=f"Noted that nothing was made .webhook, mark {mark}")
        self.make()

    def test_precheck_that_somebody_added(self):
        """With it, the bot would not run for every activity of the owner."""
        found = self.make()
        found["precheck"] = {"command": "false", "timeoutSeconds": 60}
        found["rrule"] = "0 * * * *"
        self.assertRegex(self.plan("webhook")[1], "changed: .*precheck")
        self.apply("webhook")
        self.assertEqual((found["precheck"], found["rrule"]), (None, None))
        self.assertIsNone(self.plan("webhook")[0])

    def test_made_in_another_way_than_asked(self):
        for change, says in ((lambda made: made["bot"].update(runsIn="chat"), "runs in is chat"), (lambda made: made["bot"].update(resultsTo="thread"), "results to is thread")):
            with self.subTest(says=says):
                self.setUp()

                def create(words, given, real=self.world._create, change=change):
                    result = real(words, given)
                    change(self.world.automations[-1])
                    self.world.automations[-1]["enabled"] = True
                    return result

                self.world._create = create
                code, out = self.apply("webhook")
                self.assertEqual(code, 1)
                self.assertRegex(out, f"in another way than asked: {says}. It is turned off")
                self.assertFalse(self.world.automations[-1]["enabled"])

    def test_results_that_would_go_to_github(self):
        self.world.results_line = "the pull request or issue the event happened on"
        code, out = self.apply("webhook")
        self.assertEqual(code, 1)
        self.assertRegex(out, "says that the results go to: the pull request or issue.*a result could become a comment on GitHub")
        self.assertFalse(self.world.automations[0]["enabled"])

    def test_orca_without_webhooks(self):
        self.world.event_options = {"events": {"github": ["github.issue_opened"]}, "connected": []}
        self.assert_refused("webhook", says="cannot start an automation from a webhook")
        self.assertEqual(self.report("connectors")["facts"][0], "Operator is connected to: nothing")


class AutomationsTest(StepCase):
    after = "webhook"

    def test_hourly_check_alone(self):
        self.assertRegex(" ".join(self.report("automations")["facts"]), "waiting sessions: left out")
        self.done("automations")
        self.assertEqual([item["name"] for item in self.world.automations], ["needs-human owner activity (webhook)", "needs-human hourly sync"])
        self.assertEqual([item["enabled"] for item in self.world.automations], [False, False])
        self.done("automations", "--with", "agent-wait")
        self.assertEqual(self.world.automations[-1]["name"], "needs-human waiting sessions")
        self.world.automations[-1]["rrule"] = "0 * * * *"
        self.done("automations")
        self.assertEqual(self.world.automations[-1]["rrule"], "5,15,25,35,45,55 * * * *", "once made, it is looked at without the option too")

    def test_two_that_are_gone(self):
        """Each is forgotten by its own ID, and the next command makes that one again."""
        self.done("automations", "--with", "agent-wait")
        _webhook, hourly, sessions = self.world.automations
        self.world.automations.remove(hourly)
        self.world.automations.remove(sessions)
        self.assert_blocked("automations", f"--not-made {hourly['id']} --yes")
        self.forget("automations", sessions["id"], says="does not say that")
        self.assertIn("Next: nhctl setup plan automations. The new one is turned off at first.", self.forget("automations", hourly["id"]))
        self.assert_blocked("automations", f"--not-made {sessions['id']} --yes.*nhctl setup plan automations --with agent-wait")
        self.assertIn("Next: nhctl setup plan automations --with agent-wait.", self.forget("automations", sessions["id"]))
        self.done("automations", "--with", "agent-wait")
        self.assertEqual([item["name"] for item in self.world.automations[1:]], [hourly["name"], sessions["name"]])
        self.assertNotIn(hourly["id"], [item["id"] for item in self.world.automations])

    def test_rules_of_the_instance_and_the_item(self):
        self.done("automations", "--with", "agent-wait")
        prompts = [item["prompt"] for item in self.world.automations]
        self.assertTrue(all("{{" not in prompt for prompt in prompts))
        self.assertIn(orca.NO_INSTANCE_RULES, prompts[-1])
        rules = self.world.folder / "config" / "prompts" / "agent-wait.md"
        rules.parent.mkdir()
        rules.write_text("Leave the sessions of the night alone.\n", encoding="utf-8")
        self.done("settings", "--set", "operator.log_item=item 7")
        _known, out = self.plan("automations")
        self.assertIn("+Leave the sessions of the night alone.", out)
        self.done("automations")
        self.assertIn("item 7", self.world.automations[1]["prompt"])
        self.apply("webhook")
        self.assertIn("item 7", self.world.automations[0]["prompt"])

    def test_prompt_of_the_hourly_check_without_automatic_updates(self):
        self.done("automations", "--with", "agent-wait")
        usual = [item["prompt"] for item in self.world.automations]
        self.assertNotIn("update.automatic", "".join(usual))
        self.done("settings", "--set", "update.automatic=false")
        self.done("automations")
        changed = [item["prompt"] for item in self.world.automations]
        self.assertEqual([old == new for old, new in zip(usual, changed)], [name != "hourly" for name in ("webhook", "hourly", "agent-wait")])
        self.assertIn("nh_hourly_attention.py --new-version`", changed[1])

    def test_as_in_the_manual(self):
        """The commands of the manual make what setup makes."""
        self.done("automations", "--with", "agent-wait")
        made, self.world.automations = self.world.automations, []
        text = "\n".join(path.read_text(encoding="utf-8") for path in MANUALS)
        values = {"<bot>": "Operator", "<owner>": "alice", "<repo>": "alice/inbox", "<IANA time zone, such as Europe/Berlin>": "Europe/Berlin", "<IANA time zone>": "Europe/Berlin", "<item>": orca.NO_ITEM,
                  "$S": str(self.world.home / ".agents/skills/needs-human-operator/scripts"), "$T": str(orca.TEMPLATES)}
        prompts, commands = {}, []
        for block in re.findall(r"```bash\n(.*?)```", text, re.S):
            for old, new in values.items():
                block = block.replace(old, new)
            for command in block.replace("\\\n", " ").splitlines():
                render = re.match(r"nhctl (config render .*) > <instance-dir>/tmp/(\S+)", command)
                if render:
                    prompts[render.group(2)] = shlex.split(render.group(1))
                elif command.startswith("orca automations create"):
                    commands.append(command)
        for command in commands:
            name = re.search(r'--prompt "\$\(cat <instance-dir>/tmp/(\S+)\)"', command).group(1)
            if name not in ("nh-webhook-prompt.md", "nh-hourly-prompt.md", "nh-agent-wait-prompt.md"):
                continue
            words = shlex.split(command)[1:]
            words[words.index("--prompt") + 1] = self.world.run_nhctl(prompts[name]).out.rstrip("\n")
            self.assertEqual(self.world.orca(words).code, 0)
        self.assertEqual([orca.found_fields(item) for item in self.world.automations], [orca.found_fields(item) for item in made])


if __name__ == "__main__":
    unittest.main()
