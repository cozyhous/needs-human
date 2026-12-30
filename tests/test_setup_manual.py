"""What the manuals and the skills say about `nhctl setup` works like that."""

import contextlib
import io
import json
import re
import shlex
import shutil
import unittest
from pathlib import Path

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import cli
from nhctl.setup import agents, run

from tests.setup_world import SetupCase

ROOT = Path(__file__).resolve().parent.parent
MANUALS = ROOT / "docs" / "manual"
INSTALL = MANUALS / "en" / "install.md"


def lines_of(text: str) -> list:
    """The commands of the ```bash blocks, one for each line. A line that ends with \\ goes on in the next one."""
    blocks = re.findall(r"(?ms)^ *```bash\n(.*?)^ *```$", text)
    return [line.strip() for block in blocks for line in re.sub(r"\\\n\s*", "", block).splitlines() if line.strip()]


def part(text: str, start: str, end: str) -> str:
    return text[text.index(f"\n## {start}"):text.index(f"\n## {end}")]


class InstallPageTest(SetupCase):
    """The commands of install.md, line by line, with what a person does in between."""

    def setUp(self):
        super().setUp()
        self.text = INSTALL.read_text(encoding="utf-8")
        self.values = {
            "<tool-dir>": "/tool", "<instance-dir>": self.world.folder, "<owner>": "alice", "<repo>": "alice/inbox", "<Area/City>": "Europe/Berlin", "<bot>": "Operator", "<key>": "app",
            "<name of the project>": "App", "<folder of its agent>": self.project_folder, "<name in orca repo list>": "app", "<title of its terminal>": "app-main",
            "<file with your global instructions>": self.world.home / ".agents" / "AGENTS.md",
        }
        self.skipped = []

    def follow(self, lines):
        for line in lines:
            for name, value in self.values.items():
                line = line.replace(name, str(value))
            words = shlex.split(line)
            if words[:3] == ["nhctl", "setup", "plan"]:
                self.before(words[3])
                code, out = self.apply(*words[3:])
                self.assertTrue(code == 0 or self.state(words[3]) in ("for a person", "waiting"), out)
            elif words[:2] == ["nhctl", "setup"] and "<" not in line:
                self.before(" ".join(words[2:4]))
                code, out, err = self.nhctl(*words[1:])
                self.assertEqual(code, 0, f"{line}\n{out}{err}")
            else:
                self.skipped.append(line)

    def before(self, what):
        """What the owner does in the browser and in Orca before this line."""
        if what == "installation":
            app, = self.world.apps.values()
            self.world.install(app, repositories=(self.world.repository(),))
        elif what == "bot":
            self.world.add_bot()
        elif what == "confirm webhook":
            self.world.connect()

    def states(self):
        _code, out, _err = self.nhctl("setup", "status", "--json")
        return {step["step"]: step["state"] for step in json.loads(out)["steps"]}

    def test_with_a_bot(self):
        self.follow(lines_of(part(self.text, "1. nhctl", "7. The final check")))
        self.assertEqual(self.skipped, ["/tool/install.sh", "~/.local/bin/nhctl setup status", "nhctl setup import-key <downloaded file>.pem --app-id <App ID>"])
        names = [step.name for step in run.STEPS]
        self.assertEqual(self.states(), {**dict.fromkeys(names, "done"), "trial": "to do"})
        # The final check, item by item.
        plan, confirm = lines_of(part(self.text, "7. The final check", "Without an operator bot"))
        self.world.add_terminal(self.project_folder)
        self.follow([plan])
        self.assertEqual([item["enabled"] for item in self.world.automations], [True, False, False], "1. only the webhook automation is on")
        self.world.redeliver()
        self.follow([plan])
        self.assertEqual(len(self.world.issues), 1, "3. the question is filed")
        self.world.bot_records(self.world.owner_says())
        self.values["<ID of the run>"] = self.world.runs[0]["id"]
        self.follow([confirm, plan])
        self.assertTrue(all(item["enabled"] for item in self.world.automations), "6. all are on")
        for name in ("hourly", "waiting"):
            self.world.scheduled_run(name)
        self.follow([plan])
        self.assertEqual(self.states(), dict.fromkeys(names, "done"))

    def test_without_a_bot(self):
        settings, project = lines_of(part(self.text, "Without an operator bot", "When a step stops"))
        lines = lines_of(part(self.text, "2. Files, repository, first project", "6. The operator bot and its automations"))
        self.assertRegex(lines[0] + lines[2], "plan settings .*plan project ")
        lines[0], lines[2] = settings, project
        lines.remove("nhctl setup plan watches")
        self.follow(lines)
        left_out = ("watches", "bot", "connectors", "webhook", "automations", "trial")
        self.assertIn("The steps " + ", ".join(f"`{name}`" for name in left_out[:-1]) + " and `trial` are `left out`", self.text)
        self.assertEqual(self.states(), {step.name: "left out" if step.name in left_out else "done" for step in run.STEPS})


class ByHandTest(SetupCase):
    def test_installation_by_hand_is_taken_over(self):
        """setup.md: the same files, repository and board, but no IDs in the settings, and no notes of setup."""
        self.install_until("forms")
        settings = self.world.folder / "config" / "instance.yaml"
        kept = [line for line in settings.read_text(encoding="utf-8").splitlines(True) if not line.startswith(("repository_id:", "  id: PVT"))]
        settings.write_text("".join(kept), encoding="utf-8")
        self.git("commit", "-qam", "By hand")
        self.git("push", "-q", str(self.world.repository()["bare"]), "main")
        self.git("update-ref", "refs/remotes/origin/main", "main")
        shutil.rmtree(self.world.home / ".local" / "state" / "needs-human" / "setup")
        (key, made), = self.world.boards.items()
        for step, what, known in (("repository", "repository_id", self.world.repository()["id"]), ("board", "board.id", key)):
            before = self.snapshot()
            plan, out = self.plan(step)
            self.assertIsNone(plan)
            self.assertIn(f"nhctl setup adopt {step} --id ", out)
            self.assertIn(f"ID {known}", out)
            self.assertEqual(self.snapshot(), before)
            code, _out, err = self.nhctl("setup", "adopt", step, "--id", str(known), "--yes")
            self.assertEqual((code, err), (0, ""))
            _plan, out = self.plan(step)
            self.assertRegex(out, rf"then:  {what}: not set -> {known}\n")
            self.done(step)
        self.assertEqual((len(self.world.repositories), len(self.world.boards)), (1, 1))
        self.assertEqual((self.settings()["repository_id"], self.settings()["board"]["id"], self.settings()["board"]["number"]), (self.world.repository()["id"], key, made["number"]))
        app = self.world.add_app("alice-needs-human")
        self.file.write_bytes(self.world.app_key(app))
        code, out, err = self.nhctl("setup", "import-key", str(self.file), "--app-id", str(app["id"]))
        self.assertEqual((code, err), (0, ""), out)
        self.apply("app")
        self.assertEqual(self.nhctl("setup", "confirm", "app-private", "--yes")[0], 0)
        self.assertEqual(self.state("app"), "done")
        self.assertEqual((self.settings()["github_app"]["app_id"], self.settings()["github_app"]["slug"]), (str(app["id"]), "alice-needs-human"))


class SecondInstanceTest(SetupCase):
    """A second instance with --instance on a Mac whose link and pointer file belong to another installation."""

    def nhctl(self, *args):
        return super().nhctl("--instance", self.world.folder, *args)

    def test_only_its_own_things_are_made(self):
        home = self.world.home
        link, pointer = home / ".local" / "bin" / "nhctl", home / ".config" / "needs-human" / "instance"
        link.unlink()
        link.symlink_to("/other/needs-human/bin/nhctl")
        for path, text in ((pointer, "/other/inbox\n"), (home / ".local" / "state" / "needs-human" / "repository.txt", "alice/other\n"), (home / ".agents" / "AGENTS.md", "# Rules\n")):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        before = self.snapshot()["files"]
        self.done("settings", "--set", "owner=alice", "--set", "repository=alice/inbox", "--set", "timezone=Europe/Berlin", "--unset", "operator.bot", "--set", "github_app.keychain.service=second-key",
                  "--set", f"paths.state_dir={home / 'second-state'}", "--unset", "paths.hourly_dir", "--unset", "paths.watch_dir")
        self.done("repository")
        self.done("project", "--key", "app", "--name", "App", "--folder", str(self.project_folder))
        self.done("labels")
        self.done("board", "--title", "Second")
        self.apply("views")
        for what in ("views", "workflows"):
            self.nhctl("setup", "confirm", what, "--yes")
        self.done("forms")
        code, out, err = self.nhctl("setup", "app", "--name", "alice-second")
        self.assertEqual(code, 0, out + err)
        self.apply("app")
        self.nhctl("setup", "confirm", "app-private", "--yes")
        app, = self.world.apps.values()
        self.world.install(app, repositories=(self.world.repository(),))
        self.assertIn(f"nhctl whoami in {self.project_folder}: app:claude:main", self.done("installation"))
        for step in ("skills", "rules"):
            self.assert_refused(step, says="does not lead to this checkout")
        self.assertEqual({step: self.state(step) for step in ("app", "installation", "watches", "webhook", "trial")}, {"app": "done", "installation": "done", "watches": "left out", "webhook": "left out", "trial": "left out"})
        after = self.snapshot()["files"]
        self.assertEqual({name: after.get(name) for name in before}, before)
        self.assertEqual({name.split("/")[0] for name in after if name not in before}, {"inbox", "second-state"})
        self.assertEqual((list(self.world.keychain), self.world.automations), ([("alice", "second-key")], []))


class StatusTest(SetupCase):
    def test_reason_of_many_steps_is_said_once(self):
        _code, out, _err = self.nhctl("setup", "status")
        self.assertEqual(out.count("The step settings comes first"), 1)
        self.assertEqual(len(re.findall(r"(?m)^\w+\tblocked\t", out)), len(run.STEPS) - 3)
        _code, out, _err = self.nhctl("setup", "status", "trial")
        self.assertIn("The step settings comes first", out)


class TextTest(unittest.TestCase):
    def test_every_command_exists(self):
        """Every `nhctl setup ...` in a text is one that the command line takes, with its options."""
        parser, seen = cli.build_parser(), 0
        files = [ROOT / "README.md", ROOT / "docs" / "design.md", *(MANUALS / "en").glob("*.md"), *(ROOT / "skills").rglob("*.md")]
        for path in files:
            text = path.read_text(encoding="utf-8")
            found = [line for line in lines_of(text) if re.match(r"(\S*/)?nhctl setup ", line)] + re.findall(r"`((?:\S*/)?nhctl setup [^`]+)`", text)
            for command in found:
                # What stands in [...] may be left out, <...> is any value, and # begins a comment.
                shown = re.sub(r"\s#.*|\s\.\.\.|\[[^\]]*\]|\s--help\b", " ", command)
                # A step, a thing or a file: any that exists.
                words = shlex.split(re.sub(r"<[^>]*>", "1", re.sub(r"(plan|apply|status|adopt) <\w+>", r"\1 board", shown).replace("confirm <what>", "confirm views")))[1:]
                if len(words) == 2 and words[1] in ("plan", "apply", "adopt", "confirm") or words[1:3] in (["import-key"],):
                    continue
                seen += 1
                if words[1] == "apply" and not {"--plan", "--not-made", "--drop-change"} & set(words):
                    words += ["--plan", "1"]
                words += ["--yes"] if words[1] in ("apply", "adopt", "confirm") and "--yes" not in words else []
                err = io.StringIO()
                with self.subTest(file=str(path.relative_to(ROOT)), command=command), contextlib.redirect_stderr(err):
                    try:
                        parser.parse_args(words)
                    except SystemExit:
                        self.fail(err.getvalue())
        self.assertGreater(seen, 60)

    def test_list_of_the_steps(self):
        for language in ("en", "ko"):
            line, = [line for line in (MANUALS / language / "commands.md").read_text(encoding="utf-8").splitlines() if "`install`, `system`, " in line]
            self.assertEqual(re.findall(r"`([\w-]+)`", line), [step.name for step in run.STEPS], language)

    def test_line_for_an_instance_without_a_bot(self):
        for language in ("en", "ko"):
            self.assertIn(f"\n  {agents.NO_BOT}\n", (MANUALS / language / "setup.md").read_text(encoding="utf-8"), language)


if __name__ == "__main__":
    unittest.main()
