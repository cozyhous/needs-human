"""What the manuals and the skills say about `nhctl setup` works like that."""

import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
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
        elif what == "confirm views":
            self.world.sort_views()
        elif what == "confirm workflows":
            self.world.turn_off_workflows()
        elif what == "confirm webhook":
            self.world.connect()

    def states(self):
        _code, out, _err = self.nhctl("setup", "status", "--json")
        return {step["step"]: step["state"] for step in json.loads(out)["steps"]}

    def test_with_a_bot(self):
        self.follow(lines_of(part(self.text, "1. nhctl", "7. The final check")))
        # tests/test_install.py runs the first two.
        self.assertEqual(self.skipped, ["command -v nhctl", "/tool/install.sh && ~/.local/bin/nhctl setup status", "nhctl setup import-key <downloaded file>.pem --app-id <App ID>"])
        names = [step.name for step in run.STEPS]
        self.assertEqual(self.states(), {**dict.fromkeys(names, "done"), "trial": "to do"})
        # The final check, item by item.
        plan, confirm, cancel, turn_off = lines_of(part(self.text, "7. The final check", "Without an operator bot"))
        self.world.add_terminal(self.project_folder)
        self.follow([plan])
        self.assertEqual([item["enabled"] for item in self.world.automations], [True, False, False], "1. only the webhook automation is on")
        # What the page says for a part that fails: the plan alone turns nothing off.
        known, _out = self.plan(*shlex.split(cancel)[3:])
        self.assertTrue(self.world.automations[0]["enabled"])
        code, out, err = self.nhctl(*shlex.split(turn_off.replace("<ID>", known))[1:])
        self.assertEqual((code, [item["enabled"] for item in self.world.automations]), (0, [False, False, False]), out + err)
        self.follow([plan])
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
        # Its block instead of the one of step 2, as it is.
        lines = lines_of(part(self.text, "Without an operator bot", "When a step stops")) + lines_of(part(self.text, "3. Labels, board, forms", "6. The operator bot and its automations"))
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
        # Something that the owner has filled in and not committed.
        settings.write_text(settings.read_text(encoding="utf-8").replace("timezone: Europe/Berlin", "timezone: Europe/Paris"), encoding="utf-8")
        app = self.world.add_app("alice-needs-human")
        self.file.write_bytes(self.world.app_key(app))
        self.follow_key_section(app)
        self.assertEqual((self.settings()["repository_id"], self.settings()["timezone"]), (self.world.repository()["id"], "Europe/Paris"))
        self.apply("app")
        # The board, which setup.md does by hand too, can be taken over later.
        before = self.snapshot()
        plan, out = self.plan("board")
        self.assertIsNone(plan)
        self.assertIn("nhctl setup adopt board --id ", out)
        self.assertIn(f"ID {key}", out)
        self.assertEqual(self.snapshot(), before)
        code, _out, err = self.nhctl("setup", "adopt", "board", "--id", key, "--yes")
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(self.plan("board")[1], rf"then:  board.id: not set -> {key}\n")
        self.done("board")
        self.assertEqual((len(self.world.repositories), len(self.world.boards)), (1, 1))
        self.assertEqual((self.settings()["board"]["id"], self.settings()["board"]["number"]), (key, made["number"]))
        self.assertEqual(self.nhctl("setup", "confirm", "app-private", "--yes")[0], 0)
        self.assertEqual(self.state("app"), "done")
        self.assertEqual((self.settings()["github_app"]["app_id"], self.settings()["github_app"]["slug"]), (str(app["id"]), "alice-needs-human"))

    def follow_key_section(self, app):
        """The blocks of "Put the private key into the Keychain", line by line, and nothing else. Somebody has staged a file of their own meanwhile."""
        text = (MANUALS / "en" / "setup.md").read_text(encoding="utf-8")
        section = text[text.index("\n### Put the private key into the Keychain"):text.index("\n### Install it")]
        status, address, log, difference, on_main, staged, commit, show, push, first, adopt, second, apply, store = lines_of(section)
        (self.world.folder / "mine.txt").write_text("x", encoding="utf-8")
        self.git("add", "mine.txt")

        def follow(command):
            words = shlex.split(command.removesuffix(" &&").replace("<SHA of the new commit>", self.git("rev-parse", "HEAD")))
            return self.world.tools().run([word.replace("<instance-dir>", str(self.world.folder)) for word in words])

        self.assertEqual(follow(status).out.splitlines(), ["## main", " M config/instance.yaml", "A  mine.txt"])
        fetch, log = log.split(" && ")
        self.assertEqual((fetch, follow(log).code, follow(log).out), ("git -C <instance-dir> fetch origin", 0, ""))
        self.assertEqual(follow(address).out.splitlines(), ["https://github.com/alice/inbox.git"])
        self.assertEqual([line for line in follow(difference).out.splitlines() if re.match(r"[+-]\w", line)], ["-timezone: Europe/Berlin", "+timezone: Europe/Paris"])
        self.assertEqual((on_main, follow(staged).code), ('test "$(git -C <instance-dir> branch --show-current)" = main &&', 0))
        self.assertEqual(follow(commit).code, 0)
        self.assertRegex(follow(show).out, r"(?s)Fill in the settings.*config/instance.yaml .*1 file changed")
        # The push fails once. The same line does it the next time.
        before = self.world.main()
        real, self.world.count = self.world.count, lambda what, do, lost, in_doubt=True: lost()
        self.assertNotEqual(follow(push).code, 0)
        self.world.count = real
        self.assertEqual(self.world.main(), before)
        self.assertEqual(follow(push).code, 0)
        self.git("update-ref", "refs/remotes/origin/main", "main")
        self.assertEqual((self.world.main(), self.git("status", "--porcelain")), (self.git("rev-parse", "HEAD"), "A  mine.txt"))
        self.git("rm", "--quiet", "--cached", "mine.txt")
        (self.world.folder / "mine.txt").unlink()
        _code, out, _err = self.nhctl(*shlex.split(first)[1:])
        number, = re.findall(r"nhctl setup adopt repository --id (\d+)", out) or re.findall(r"ID (\d+)", out)[:1]
        _code, out, err = self.nhctl(*shlex.split(adopt.replace("<ID of the repository>", number))[1:])
        self.assertEqual(err, "")
        _code, out, _err = self.nhctl(*shlex.split(second)[1:])
        self.assertRegex(out, rf"then:  repository_id: not set -> {number}\n")
        plan, = re.findall(r"(?m)^plan\t(\w+)", out)
        for command in (apply.replace("<ID of the plan>", plan), store.replace("<downloaded file>.pem", str(self.file)).replace("<App ID>", str(app["id"]))):
            code, out, err = self.nhctl(*shlex.split(command)[1:])
            self.assertEqual((code, err), (0, ""), out)


class CommitBlockTest(unittest.TestCase):
    """The blocks of setup.md that commit in the instance folder, as they are written, in both languages and both shells."""

    def setUp(self):
        self.home = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.folder = self.home / "in box"
        shutil.copytree(ROOT / "templates" / "instance", self.folder, ignore=shutil.ignore_patterns("issue-forms", "prompts"))
        self.environment = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "GIT_CONFIG_GLOBAL": "/dev/null", **{f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER") for what, value in (("NAME", "A"), ("EMAIL", "a@example.com"))}}
        for command in (("init", "--quiet", "-b", "main"), ("add", "."), ("commit", "--quiet", "-m", "first")):
            self.git(*command)

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.folder), *args], capture_output=True, text=True, check=True, env=self.environment).stdout

    def add(self, path, line="# x"):
        file = self.folder / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text((file.read_text(encoding="utf-8") if file.exists() else "") + f"{line}\n", encoding="utf-8")

    def each(self):
        """(which block, a function that runs it)"""
        for language in ("en", "ko"):
            text = (MANUALS / language / "setup.md").read_text(encoding="utf-8")
            for message in ("Fill in the settings", "Make the issue forms"):
                block, = [block for block in re.findall(r"(?ms)^```bash\n(.*?)^```$", text) if message in block]
                forms = sorted(form.stem for form in (ROOT / "templates" / "instance" / "issue-forms" / language).iterdir())
                if message == "Make the issue forms":
                    self.assertIn(f"set -- .github/ISSUE_TEMPLATE/{{{','.join(forms)}}}.yml", block)
                for shell in ("/bin/bash", "/bin/zsh"):
                    with self.subTest(language=language, message=message, shell=shell):
                        self.setUp()
                        self.add("config/instance.yaml")
                        if message == "Make the issue forms":
                            for form in forms:
                                self.add(f".github/ISSUE_TEMPLATE/{form}.yml")
                        command = block.replace("<instance-dir>", shlex.quote(str(self.folder)))
                        yield message, lambda command=command, shell=shell: subprocess.run([shell, "-c", command], capture_output=True, text=True, timeout=60, check=False, env=self.environment)

    def test_only_these_files(self):
        """Two files of somebody else stay as they are: one that is staged, and one in the folder of the forms that no commit has."""
        for message, follow in self.each():
            self.add("mine.txt")
            self.git("add", "mine.txt")
            self.add(".github/ISSUE_TEMPLATE/mine.local")
            self.assertIn(message, follow().stdout)
            forms = [] if message == "Fill in the settings" else [f".github/ISSUE_TEMPLATE/{name}.yml" for name in ("approval", "config", "decision", "discussion", "request", "review")]
            self.assertEqual(self.git("show", "--name-only", "--format=").split(), [*forms, "config/instance.yaml"])
            self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all").splitlines(), ["A  mine.txt", "?? .github/ISSUE_TEMPLATE/mine.local"])

    def test_other_branch(self):
        for _message, follow in self.each():
            self.git("switch", "--quiet", "-c", "main-test")
            before = self.git("status", "--porcelain")
            self.assertEqual((follow().stdout, self.git("log", "--format=%s"), self.git("status", "--porcelain")), ("", "first\n", before))

    def test_something_is_staged_in_one_of_them(self):
        """The file in the folder is as it was again, so only the index has the work of somebody else."""
        for message, follow in self.each():
            path = "registry/projects.yaml" if message == "Fill in the settings" else ".github/ISSUE_TEMPLATE/request.yml"
            self.add(path, "# of somebody")
            self.git("add", path)
            (self.folder / path).unlink()
            if message == "Fill in the settings":
                (self.folder / path).write_text(self.git("show", "HEAD:" + path), encoding="utf-8")
            staged = self.git("ls-files", "--stage")
            self.assertEqual((follow().stdout, self.git("log", "--format=%s"), self.git("ls-files", "--stage")), ("", "first\n", staged))

    def test_once_more_after_a_hook_has_refused_it(self):
        for message, follow in self.each():
            hook = self.folder / ".git" / "hooks" / "pre-commit"
            hook.parent.mkdir(exist_ok=True)
            hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            hook.chmod(0o755)
            self.assertNotIn(message, follow().stdout)
            hook.unlink()
            self.assertIn(message, follow().stdout)
            self.assertEqual(self.git("status", "--porcelain"), "")


class FolderBlockTest(unittest.TestCase):
    """The blocks of setup.md that make the folders, in both shells, with a gh that only makes an empty repository, or a tool folder with the templates."""

    def setUp(self):
        self.home = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        gh = self.home / "bin" / "gh"
        gh.parent.mkdir()
        gh.write_text('#!/bin/sh\n[ "$2" = create ] && exit 0\n[ -z "$(ls -A "$4" 2>/dev/null)" ] || { echo "not empty" >&2; exit 1; }\n'
                      f'if [ "$3" = cozyhous/needs-human ]; then mkdir "$4" && cp -R {shlex.quote(str(ROOT / "templates"))} "$4"/ && printf "#!/bin/sh\\ntouch {self.home}/was-run\\n" >"$4"/install.sh && exec chmod +x "$4"/install.sh; fi\n'
                      'exec git init --quiet -b start "$4"\n', encoding="utf-8")
        gh.chmod(0o755)
        self.folder, self.tool, self.pointer = self.home / "inbox", self.home / "tool", self.home / ".config" / "needs-human" / "instance"

    def follow(self, shell, start="Issue repository and instance folder", end="A second installation"):
        text = (MANUALS / "en" / "setup.md").read_text(encoding="utf-8")
        section = text[text.index(f"\n### {start}\n"):text.index(f"\n### {end}\n")]
        block, = re.findall(r"(?ms)^```bash\n(.*?)^```$", section)
        for name, value in (("<repo>", "alice/inbox"), ("<instance-dir>", self.folder), ("<tool-dir>", self.tool if start != "Issue repository and instance folder" else ROOT)):
            block = block.replace(name, shlex.quote(str(value)))
        return subprocess.run([shell, "-c", block], capture_output=True, text=True, timeout=60, check=False, env={"HOME": str(self.home), "PATH": f"{self.home}/bin:/usr/bin:/bin"})

    def test_empty_place(self):
        for shell in ("/bin/bash", "/bin/zsh"):
            with self.subTest(shell=shell):
                result = self.follow(shell)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.pointer.read_text(encoding="utf-8"), f"{self.folder}\n")
                self.assertEqual({path.name for path in self.folder.iterdir()}, {".git", ".gitignore", "config", "registry"})
                self.assertEqual((self.folder / ".git" / "HEAD").read_text(encoding="utf-8"), "ref: refs/heads/main\n")
                shutil.rmtree(self.folder)
                self.pointer.unlink()

    def test_second_installation(self):
        """The link and the file that names the instance folder are of the first one."""
        link = self.home / ".local" / "bin" / "nhctl"
        for path in (link, self.pointer):
            path.parent.mkdir(parents=True)
        link.symlink_to("/other/tool/bin/nhctl")
        self.pointer.write_text("/other/inbox\n", encoding="utf-8")
        for shell in ("/bin/bash", "/bin/zsh"):
            with self.subTest(shell=shell):
                result = self.follow(shell, "A second installation", "Labels")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual({path.name for path in self.folder.iterdir()}, {".git", ".gitignore", "config", "registry"})
                self.assertEqual((self.folder / ".git" / "HEAD").read_text(encoding="utf-8"), "ref: refs/heads/main\n")
                self.assertEqual((os.readlink(link), self.pointer.read_text(encoding="utf-8")), ("/other/tool/bin/nhctl", "/other/inbox\n"))
                self.assertFalse((self.home / "was-run").exists(), "install.sh was run")
                # A folder that is there already stops it before anything is copied.
                self.assertNotEqual(self.follow(shell, "A second installation", "Labels").returncode, 0)
                shutil.rmtree(self.folder)
                shutil.rmtree(self.tool)

    def test_place_of_another_installation(self):
        self.pointer.parent.mkdir(parents=True)
        self.pointer.write_text("/other/inbox\n", encoding="utf-8")
        for shell in ("/bin/bash", "/bin/zsh"):
            with self.subTest(shell=shell, there="file"):
                self.assertNotEqual(self.follow(shell).returncode, 0)
                self.assertEqual(self.pointer.read_text(encoding="utf-8"), "/other/inbox\n")
                shutil.rmtree(self.folder)
            with self.subTest(shell=shell, there="folder"):
                self.folder.mkdir()
                (self.folder / "thesis.txt").write_text("x", encoding="utf-8")
                self.assertNotEqual(self.follow(shell).returncode, 0)
                self.assertEqual([path.name for path in self.folder.iterdir()], ["thesis.txt"])
                shutil.rmtree(self.folder)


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
        self.world.sort_views()
        self.world.turn_off_workflows()
        for what in ("views", "workflows"):
            self.confirmed(what)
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
        self.assertEqual({name if name.startswith(".") else name.split("/")[0] for name in after if name not in before}, {"inbox", "second-state", ".config/needs-human/setup.lock"})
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
