"""The instance folder, the settings, and the commands nhctl config and setup. No network and no Keychain."""

from __future__ import annotations

import contextlib
import functools
import io
import json
import os
import re
import shutil
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

import yaml

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import cli, config, former, update
from nhctl.errors import NhctlError
from nhctl.setup.base import Result, Tools
from nhctl.setup.run import STEPS
from nhctl.text import LANGUAGES
from nhctl.update import CheckoutResult, UpdateResult
from tests.helpers import sample_registry, without_env

FIXTURE = tests.INSTANCE
SETTINGS = tests.SETTINGS


def run_cli(argv: list) -> tuple:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(argv, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


class InstanceTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.directory = Path(self._temp.name)

    def tearDown(self):
        self._temp.cleanup()
        config.reset_instance()

    def write(self, text: str) -> Path:
        """An instance folder with these settings."""
        path = self.directory / config.SETTINGS_PATH
        path.parent.mkdir(exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
        return self.directory

    def test_fixture_values_and_constants(self):
        config.reset_instance()
        self.assertEqual(config.REPO_FULL_NAME, "example-owner/example-inbox")
        self.assertEqual((config.REPO_OWNER, config.REPO_NAME), ("example-owner", "example-inbox"))
        self.assertEqual(config.APP_BOT_LOGIN, "example-nh[bot]")
        self.assertEqual((config.BOARD_OWNER, config.BOARD_NUMBER), ("example-owner", 7))
        self.assertEqual(config.OPERATOR_AGENT, "global:claude:operator")
        with self.assertRaises(AttributeError):
            config.NOT_A_SETTING  # noqa: B018

    def test_example_file_needs_filling(self):
        with self.assertRaises(NhctlError) as raised:
            config.load_instance(tests.TEMPLATES)
        self.assertIn("fill in", str(raised.exception))

    def test_missing_and_invalid_files(self):
        with self.assertRaises(NhctlError):
            config.load_instance(self.directory / "none")
        base = SETTINGS.read_text(encoding="utf-8")
        cases = {
            "repository": base.replace("repository: example-owner/example-inbox", "repository: example-inbox"),
            "board.number": base.replace("number: 7", "number: seven"),
            "owner": base.replace("owner: example-owner\n", "", 1),
            "version": base.replace("version: 1", "version: 2"),
        }
        for name, text in cases.items():
            with self.subTest(name=name), self.assertRaises(NhctlError):
                config.load_instance(self.write(text))

    def test_language(self):
        """language chooses the texts in issues. The operator bot writes in the same language unless operator.language names another."""
        base = SETTINGS.read_text(encoding="utf-8")
        bot = "  bot: Operator\n"
        for setting, line, language, operator in (
            ("", "", "en", "English"), ("language:\n", "  language:\n", "en", "English"), ("language: ko\n", "", "ko", "Korean"),
            ("language: ko\n", "  language: Brazilian Portuguese\n", "ko", "Brazilian Portuguese"),
        ):
            with self.subTest(setting=setting, line=line):
                value = config.load_instance(self.write(setting + base.replace(bot, bot + line)))
                self.assertEqual(value.values()["language"], language)
                self.assertEqual(value.values()["operator.language"], operator)
                self.assertEqual(config.template_values(value)["LANGUAGE"], operator)
                config.reset_instance(value)
                self.assertIs(config.texts(), LANGUAGES[language])
        for setting in ("fr", "Korean", "[en, ko]"):
            with self.subTest(setting=setting), self.assertRaisesRegex(NhctlError, "language must be"):
                config.load_instance(self.write(f"language: {setting}\n{base}"))

    def test_paths_and_state_dir(self):
        path = self.write(SETTINGS.read_text(encoding="utf-8") + "paths:\n  state_dir: ~/nh-state\n")
        value = config.load_instance(path)
        with without_env("NHCTL_STATE_DIR"):
            self.assertEqual(value.values()["paths.hourly_dir"], str(Path.home() / "nh-state" / config.HOURLY_DIR_NAME))
        config.reset_instance(value)
        with without_env("NHCTL_STATE_DIR"):
            self.assertEqual(config.default_state_dir(), Path.home() / "nh-state")
        with mock.patch.dict(os.environ, {"NHCTL_STATE_DIR": "/tmp/explicit"}):
            self.assertEqual(config.default_state_dir(), Path("/tmp/explicit"))

    def test_state_dir_variable_moves_every_folder(self):
        """When a test only moves the state folder, the hourly and watch folders of the settings must not be the real ones."""
        text = SETTINGS.read_text(encoding="utf-8") + "paths: {state_dir: ~/s, hourly_dir: ~/h, watch_dir: ~/w}\n"
        value = config.load_instance(self.write(text))
        names = ("paths.state_dir", "paths.hourly_dir", "paths.watch_dir")
        with without_env("NHCTL_STATE_DIR"):
            self.assertEqual([value.values()[name] for name in names], [str(Path.home() / name) for name in "shw"])
        with mock.patch.dict(os.environ, {"NHCTL_STATE_DIR": "/tmp/t"}):
            self.assertEqual([value.values()[name] for name in names], ["/tmp/t", f"/tmp/t/{config.HOURLY_DIR_NAME}", f"/tmp/t/{config.WATCH_DIR_NAME}"])

    def test_new_settings_have_defaults(self):
        base = SETTINGS.read_text(encoding="utf-8")
        values = config.load_instance(FIXTURE).values()
        self.assertEqual((values["link_bare_numbers"], values["update.tool_branch"], values["update.automatic"]), ("true", "release", "true"))
        values = config.load_instance(self.write(base + "link_bare_numbers: false\nupdate: {tool_branch: main, automatic: false}\n")).values()
        self.assertEqual((values["link_bare_numbers"], values["update.tool_branch"], values["update.automatic"]), ("false", "main", "false"))
        with self.assertRaisesRegex(NhctlError, r"update.automatic must be true or false \(sometimes\)"):
            config.load_instance(self.write(base + "update: {automatic: sometimes}\n"))
        with self.assertRaises(NhctlError) as raised:
            config.load_instance(self.write(base + "link_bare_numbers: later\n"))
        self.assertIn("link_bare_numbers", str(raised.exception))

    def test_section_that_is_left_out(self):
        """The key is optional: settings without it stay valid and mean no."""
        base = SETTINGS.read_text(encoding="utf-8")
        self.assertFalse(config.load_instance(self.write(base)).rules_left_out)
        for text in ("true", "false"):
            self.assertEqual(config.load_instance(self.write(f"{base}rules_left_out: {text}\n")).values()["rules_left_out"], text)
        with self.assertRaises(NhctlError) as raised:
            config.load_instance(self.write(base + "rules_left_out: later\n"))
        self.assertIn("rules_left_out", str(raised.exception))

    def test_state_folders_are_absolute(self):
        """A relative path would use other locks and records in every working directory."""
        base = SETTINGS.read_text(encoding="utf-8")
        for name in ("state_dir", "hourly_dir", "watch_dir"):
            with self.subTest(name=name), self.assertRaisesRegex(NhctlError, f"paths.{name}.*relative"):
                config.load_instance(self.write(base + f"paths: {{{name}: relative}}\n"))
        config.reset_instance(config.load_instance(FIXTURE))
        for value in ("", "relative"):
            with self.subTest(value=value), mock.patch.dict(os.environ, {"NHCTL_STATE_DIR": value}):
                with self.assertRaisesRegex(NhctlError, "NHCTL_STATE_DIR"):
                    config.default_state_dir()
        for value in ("", "relative"):
            with self.subTest(xdg=value), mock.patch.dict(os.environ, {"XDG_STATE_HOME": value}), without_env("NHCTL_STATE_DIR"):
                self.assertEqual(config.default_state_dir(), Path.home() / ".local" / "state" / "needs-human")

    def test_state_dir_option_must_be_an_absolute_path(self):
        """An empty shell variable must not create state files in the working directory."""
        for value in ("", " ", "relative", "."):
            with self.subTest(value=value), contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as stopped:
                run_cli(["--agent", "global:claude:operator", "board", "sync", "--dry-run", "--state-dir", value])
            self.assertEqual(stopped.exception.code, 2)
            self.assertIn("--state-dir", err.getvalue())

    def test_misplaced_settings_are_reported(self):
        """If the check passed while a value was ignored, settings made for a test would use the real state folder."""
        base = SETTINGS.read_text(encoding="utf-8")
        value = config.load_instance(self.write(base + "paths.state_dir: /tmp/sandbox\nwatch: {request.stale_days: 9}\n"))
        self.assertEqual(value.unknown_keys, ("paths.state_dir", "watch.request.stale_days"))
        with self.assertRaisesRegex(NhctlError, "paths must hold keys and values"):
            config.load_instance(self.write(base + "paths: bla\n"))
        # When all values of a group are commented out, YAML reads it as empty.
        self.assertIsNone(config.load_instance(self.write(base + "paths:\n")).state_dir)

    def test_folder_with_an_unknown_owner_is_refused(self):
        """When the note is there but its owner cannot be read, the folder is not taken for a new one. Two repositories could share records."""
        makers = {"broken link": lambda path: path.symlink_to("none.txt"), "link to itself": lambda path: path.symlink_to(path.name),
                  "empty file": lambda path: path.touch(), "folder": lambda path: path.mkdir()}
        for name, make in makers.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                state = Path(folder)
                make(state / config.FOLDER_OWNER_FILE)
                for call in (config.claim_folder, config.check_folder_owner):
                    with self.assertRaisesRegex(NhctlError, "Could not tell which repository|an unknown repository"):
                        call(state, "alice/inbox")
                self.assertEqual([path.name for path in state.iterdir()], [config.FOLDER_OWNER_FILE])

    def test_folder_of_another_repository_is_refused(self):
        """The relay records and watch state of another repository with the same numbers are neither read nor written."""
        state = Path(os.path.realpath(self._temp.name)) / "state"
        self.assertEqual(config.claim_folder(state, "alice/inbox"), state)
        self.assertEqual((state / config.FOLDER_OWNER_FILE).read_text(encoding="utf-8"), "alice/inbox\n")
        config.claim_folder(state, "Alice/Inbox")
        with self.assertRaisesRegex(NhctlError, "is the state folder of alice/inbox, so it is not used for bob/inbox"):
            config.claim_folder(state, "bob/inbox")
        self.assertEqual(sorted(path.name for path in state.iterdir()), [config.FOLDER_OWNER_FILE])
        # Another run wrote the note and removed it again while this one was writing it: the owner is unknown.
        with mock.patch.object(os, "link", side_effect=FileExistsError), self.assertRaisesRegex(NhctlError, "Could not tell which repository"):
            config.claim_folder(state.parent / "other", "alice/inbox")
        with mock.patch.dict(os.environ, {"NHCTL_STATE_DIR": str(state)}):
            for command in (["config", "show"], ["config", "get", "paths.watch_dir"], ["config", "check"]):
                with self.subTest(command=command):
                    code, out, err = run_cli(command)
                    self.assertEqual((code, out), (1, ""))
                    self.assertIn("the state folder of alice/inbox", err)

    def test_unknown_keys_do_not_stop(self):
        """Settings can be read when only the tool or only the instance was updated. Unknown keys are kept for the notice."""
        base = SETTINGS.read_text(encoding="utf-8")
        self.assertEqual(config.load_instance(FIXTURE).unknown_keys, ())
        folder = self.write(base.replace("  bot: Operator\n", "  bot: Operator\n  shift: night\n") + "later: {a: 1, b: 2}\nwatch: {request: {color: red}}\n")
        self.assertEqual(config.load_instance(folder).unknown_keys, ("operator.shift", "later", "watch.request.color"))

    def test_every_setting_is_shown(self):
        self.assertEqual(set(config.SETTING_KEYS) - {"version"} - set(config.load_instance(FIXTURE).values()), set())

    @without_env("NHCTL_STATE_DIR")
    def test_watch_defaults_and_values(self):
        base = SETTINGS.read_text(encoding="utf-8")
        values = config.load_instance(self.write(base + "paths:\n  state_dir: ~/nh-state\n")).values()
        self.assertEqual(values["paths.watch_dir"], str(Path.home() / "nh-state" / config.WATCH_DIR_NAME))
        self.assertEqual(
            {key: values[key] for key in values if key.startswith("watch.")},
            {
                "watch.started": "",
                "watch.request.unaccepted_minutes": "120",
                "watch.request.stale_days": "3",
                "watch.decision.grace_minutes": "20",
                "watch.question.answer_minutes": "120",
                "watch.question.escalate_minutes": "45",
                "watch.agent_wait.idle_minutes": "30",
                "watch.agent_wait.question_pattern": config.DEFAULT_QUESTION_PATTERN,
            },
        )
        # A regular expression can contain angle brackets, so that does not make it a placeholder.
        text = """\
            paths: {watch_dir: ~/nh-watch}
            watch:
              request: {unaccepted_minutes: 15, stale_days: 9}
              decision: {grace_minutes: 1}
              agent_wait:
                idle_minutes: 45
                question_pattern: '(?P<ask>please|\\?)'
            """
        values = config.load_instance(self.write(base + textwrap.dedent(text))).values()
        self.assertEqual(values["paths.watch_dir"], str(Path.home() / "nh-watch"))
        self.assertEqual((values["watch.request.unaccepted_minutes"], values["watch.request.stale_days"]), ("15", "9"))
        self.assertEqual((values["watch.decision.grace_minutes"], values["watch.agent_wait.idle_minutes"]), ("1", "45"))
        self.assertEqual(values["watch.agent_wait.question_pattern"], r"(?P<ask>please|\?)")

    def test_everything_that_is_missing_is_named_at_once(self):
        example = (tests.TEMPLATES / config.SETTINGS_PATH).read_text(encoding="utf-8")
        with self.assertRaises(NhctlError) as raised:
            config.load_instance(self.write(example))
        text = str(raised.exception)
        required = ("owner", "repository", "board.owner", "board.number", "github_app.slug", "github_app.app_id", "github_app.installation_id",
                    "github_app.keychain.account", "operator.bot")
        self.assertEqual([key for key in required if f"fill in {key} (now <" not in text], [])
        self.assertEqual(text.count("Instance settings"), 1)
        partial = config.read_partial(self.directory)
        self.assertEqual(set(partial.problems), set(required))
        self.assertEqual((partial.fields["owner"], partial.fields["operator_agent"]), (None, "global:claude:operator"))
        # A value that is not there at all is told apart from one that is not filled in.
        partial = config.read_partial(self.write(example.replace("owner: <GitHub login of the owner>  ", "# owner")))
        self.assertIn("owner is missing", partial.problems["owner"])

    def test_one_wrong_group_is_one_problem(self):
        with self.assertRaises(NhctlError) as raised:
            config.load_instance(self.write(SETTINGS.read_text(encoding="utf-8").replace("board:\n", "board: none\nboard_before:\n")))
        self.assertEqual(str(raised.exception).count("board must hold keys and values"), 1)

    def test_optional_settings_for_setup(self):
        """nhctl setup fills in the IDs, and other commands show them."""
        base = SETTINGS.read_text(encoding="utf-8")
        added = """\
            repository_id: 4711
            timezone: Europe/Berlin
            paths: {rules_files: [~/one.md, /two.md]}
            watch: {started: 2030-01-31}
            """
        text = base.replace("  number: 7\n", "  number: 7\n  id: PVT_x\n").replace("  bot: Operator\n", "  bot: Operator\n  log_item: item 7\n  automation_prefix: '[trial]'\n")
        value = config.load_instance(self.write(text + textwrap.dedent(added)))
        shown = value.values()
        self.assertEqual(
            [shown[key] for key in ("repository_id", "timezone", "board.id", "operator.log_item", "operator.automation_prefix", "watch.started", "paths.rules_files")],
            ["4711", "Europe/Berlin", "PVT_x", "item 7", "[trial]", "2030-01-31", f"{Path.home()}/one.md:/two.md"],
        )
        self.assertEqual(value.unknown_keys, ())
        for wrong, reason in (
            ("repository_id: inbox", "repository_id must be a number"),
            ("timezone: Berlin", "must be an IANA time zone"),
            ("timezone: Europe", "must be an IANA time zone"),
            ("paths: {rules_files: ~/one.md}", "must be a list of paths"),
            ("paths: {rules_files: [one.md]}", "must be absolute"),
            ("watch: {started: soon}", "must be a date"),
        ):
            with self.subTest(wrong=wrong), self.assertRaises(NhctlError) as raised:
                config.load_instance(self.write(f"{base}{wrong}\n"))
            self.assertIn(reason, str(raised.exception))

    def test_default_pattern_is_ascii(self):
        """It holds the words of every language, and `config show` prints it."""
        self.assertTrue(config.DEFAULT_QUESTION_PATTERN.isascii())
        self.assertIn(r"owner['\u2019]s", config.DEFAULT_QUESTION_PATTERN)

    def test_example_shows_watch_defaults(self):
        """The limits of the watches in the example file are the defaults."""
        text = (tests.TEMPLATES / config.SETTINGS_PATH).read_text(encoding="utf-8")
        watch = text[text.index("\nwatch:\n"):]
        base = SETTINGS.read_text(encoding="utf-8")
        shown = lambda text: {key: value for key, value in config.load_instance(self.write(base + text)).values().items() if key.startswith("watch.")}
        self.assertEqual(shown(watch), {**config.WatchSettings().values(), "watch.started": ""})
        self.assertIn("por favor", shown(watch.replace("# question_pattern:", "question_pattern:"))["watch.agent_wait.question_pattern"])

    def test_invalid_watch_values(self):
        base = SETTINGS.read_text(encoding="utf-8")
        cases = {
            "watch.request.stale_days": "watch: {request: {stale_days: 0}}",
            "watch.request.unaccepted_minutes": "watch: {request: {unaccepted_minutes: 1.5}}",
            "watch.decision.grace_minutes": "watch: {decision: {grace_minutes: -5}}",
            "watch.question.answer_minutes": "watch: {question: {answer_minutes: two}}",
            "watch.agent_wait.idle_minutes": "watch: {agent_wait: {idle_minutes: [30]}}",
            "watch.agent_wait.question_pattern": "watch: {agent_wait: {question_pattern: '('}}",
        }
        for key, text in cases.items():
            with self.subTest(key=key), self.assertRaises(NhctlError) as raised:
                config.load_instance(self.write(base + text + "\n"))
            self.assertIn(key, str(raised.exception))
        with self.assertRaises(NhctlError) as raised:
            config.load_instance(self.write(base + "watch: {agent_wait: {question_pattern: '<pattern>'}}\n"))
        self.assertIn("fill in", str(raised.exception))

    def test_render_template(self):
        values = config.template_values(config.load_instance(FIXTURE), {"ITEM": "item 3"})
        text, missing = config.render_template("{{REPO}} {{REPO_NAME}} {{BOARD}} {{INSTANCE_DIR}} {{ITEM}} {{SCOPE}} {{lower}}", values)
        self.assertEqual(text, f"example-owner/example-inbox example-inbox example-owner/7 {FIXTURE} item 3 {{{{SCOPE}}}} {{{{lower}}}}")
        self.assertEqual(missing, ["SCOPE"])


class InstanceFolderTest(unittest.TestCase):
    """How the instance folder is chosen: --instance, NHCTL_INSTANCE_DIR, ~/.config/needs-human/instance."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(os.path.realpath(temp.name))
        environment = mock.patch.dict(os.environ, {"HOME": str(self.base), "XDG_CONFIG_HOME": str(self.base / "xdg")})
        environment.start()
        self.addCleanup(environment.stop)
        del os.environ["NHCTL_INSTANCE_DIR"]
        config.reset_instance()
        self.addCleanup(config.reset_instance)

    def instance(self, name: str) -> Path:
        """An instance folder for a repository of that name."""
        folder = self.base / name
        shutil.copytree(FIXTURE, folder)
        settings = folder / config.SETTINGS_PATH
        settings.write_text(settings.read_text(encoding="utf-8").replace("example-inbox", name), encoding="utf-8")
        return folder

    def point_to(self, text: str) -> None:
        config.pointer_file().parent.mkdir(parents=True, exist_ok=True)
        config.pointer_file().write_text(text, encoding="utf-8")

    def used(self, *options: str) -> str:
        code, out, err = run_cli([*options, "config", "get", "repository"])
        return out.strip() if code == 0 else err

    def test_order(self):
        by_file, by_env, by_option = (self.instance(name) for name in ("file", "env", "option"))
        self.assertEqual(config.pointer_file(), self.base / ".config" / "needs-human" / "instance")
        self.assertIn("nhctl setup status", self.used())
        self.point_to(f"{by_file}\n")
        self.assertEqual(self.used(), "example-owner/file")
        with mock.patch.dict(os.environ, {"NHCTL_INSTANCE_DIR": str(by_env)}):
            self.assertEqual(self.used(), "example-owner/env")
            self.assertEqual(self.used("--instance", str(by_option)), "example-owner/option")
            self.assertEqual(self.used(), "example-owner/env")
        self.assertEqual(self.used(), "example-owner/file")

    def test_option_reaches_child_processes(self):
        folder = self.instance("option")
        with config.use_instance(os.path.relpath(folder)):
            self.assertEqual(os.environ["NHCTL_INSTANCE_DIR"], str(folder))
        self.assertNotIn("NHCTL_INSTANCE_DIR", os.environ)

    def test_empty_values_do_not_fall_through(self):
        """A command with an empty variable must not use the real instance of the pointer file or the working directory."""
        self.point_to(f"{self.instance('file')}\n")
        with mock.patch.dict(os.environ, {"NHCTL_INSTANCE_DIR": ""}):
            self.assertIn("must be absolute", self.used())
            code, out, _err = run_cli(["--version"])
            self.assertEqual(code, 0)
            self.assertIn("must be absolute", out)
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            run_cli(["--instance", "", "config", "get", "repository"])
        self.assertIn("The instance folder path cannot be blank.", err.getvalue())

    def test_one_folder_for_the_whole_command(self):
        """When the pointer changes while a command runs, settings, Registry, update and child processes still use the same folder."""
        first, second = self.instance("first"), self.instance("second")
        self.point_to(f"{first}\n")
        with config.use_instance():
            self.assertEqual(config.REPO_NAME, "first")
            self.point_to(f"{second}\n")
            self.assertEqual(config.instance_folder().path, first)
            self.assertEqual(config.instance_folder().source, str(config.pointer_file()))
            self.assertEqual(update.default_checkouts()[1].path, first)
            self.assertEqual(os.environ["NHCTL_INSTANCE_DIR"], str(first))
        self.assertEqual(self.used(), "example-owner/second")
        config.pointer_file().unlink()
        with config.use_instance():
            self.point_to(f"{first}\n")
            with self.assertRaisesRegex(NhctlError, "No instance folder is set"):
                config.instance_folder()

    def test_current_folder_is_not_searched(self):
        """An untrusted repository cannot change the instance."""
        folder = self.instance("found")
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        os.chdir(folder)
        self.assertIn("No instance folder is set", self.used())

    def test_former_variables_stop(self):
        """Nobody should believe that a former variable chose the instance or turned something off. Every command stops, before it updates or reads anything."""
        folder = self.instance("env")
        self.assertEqual(set(former.VARIABLES), {f"CPCTL_{name}" for name in ("INSTANCE", "INSTANCE_DIR", "NO_BOARD_SYNC", "NO_UPDATE_CHECK", "PYTHON", "STATE_DIR")})
        commands = (["config", "get", "repository"], ["--instance", str(folder), "config", "get", "repository"], ["self-update"], ["issue", "list"], ["--version"])
        for name, now in former.VARIABLES.items():
            for value in (str(folder), ""):
                for command in commands:
                    with self.subTest(name=name, value=value, command=command), mock.patch.dict(os.environ, {name: value, "NHCTL_INSTANCE_DIR": str(folder)}):
                        out, err, updater = io.StringIO(), io.StringIO(), mock.Mock()
                        code = cli.main(command, out=out, err=err, rest_factory=mock.Mock(side_effect=AssertionError), updater=updater)
                        self.assertEqual((code, out.getvalue(), err.getvalue()), (1, "", f"nhctl: The environment variable {name} is no longer used. Unset it and use {now}.\n"))
                        self.assertEqual(updater.mock_calls, [])
        with mock.patch.dict(os.environ, {**dict.fromkeys(former.SCRIPT_VARIABLES, "x"), "NHCTL_INSTANCE_DIR": str(folder)}):
            self.assertEqual(self.used(), "example-owner/env")

    def test_wrong_folders(self):
        with mock.patch.dict(os.environ, {"NHCTL_INSTANCE_DIR": "inbox"}):
            self.assertIn("must be absolute", self.used())
        for text, reason in (("", "exactly one line"), ("/a\n/b\n", "exactly one line"), ("inbox", "must be absolute")):
            with self.subTest(text=text):
                self.point_to(text)
                self.assertIn(reason, self.used())
        self.point_to(str(self.base / "none"))
        self.assertIn(str(self.base / "none" / config.SETTINGS_PATH), self.used())


class SetupStatusTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(os.path.realpath(temp.name)) / "instance"
        self.addCleanup(config.reset_instance)

    def status(self, *options: str) -> tuple:
        code, out, _err = self.run_setup(*options, "setup", "status", "--json")
        return code, json.loads(out)

    @staticmethod
    def run_setup(*args: str) -> tuple:
        """The command on a Mac on which no other program can be started."""
        class Nothing(Tools):
            def run(self, command, text=None, folder=None, timeout=60.0):
                return Result(1, "", "")

            def find(self, name):
                return None

        out, err = io.StringIO(), io.StringIO()
        return cli.main(list(args), out=out, err=err, tools=Nothing()), out.getvalue(), err.getvalue()

    def test_complete_instance(self):
        """The folder is right, whatever the steps are waiting for."""
        code, data = self.status()
        self.assertEqual((code, data["missing"], data["problem"]), (1, [], None))
        self.assertEqual((data["tool_dir"], data["instance_dir"], data["source"]), (str(tests.ROOT), str(FIXTURE), "NHCTL_INSTANCE_DIR"))
        self.assertEqual({step["step"] for step in data["steps"]}, {step.name for step in STEPS})
        code, out, _err = self.run_setup("setup", "status")
        self.assertEqual(code, 1)
        self.assertIn(f"instance\t{FIXTURE}\tNHCTL_INSTANCE_DIR\n", out)
        self.assertRegex(out, r"(?m)^next\tnhctl setup plan \w+$")

    def test_runs_without_an_instance(self):
        with mock.patch.dict(os.environ):
            del os.environ["NHCTL_INSTANCE_DIR"]
            code, data = self.status()
            self.assertEqual((code, data["instance_dir"]), (1, None))
            self.assertIn("No instance folder is set", data["problem"])
            code, out, _err = run_cli(["--version"])
            self.assertEqual(code, 0)
            self.assertIn(str(tests.ROOT), out)
            self.assertIn("No instance folder is set", out)
        code, data = self.status("--instance", str(self.folder))
        self.assertEqual(code, 1)
        self.assertIn("does not exist", data["problem"])

    def test_missing_files(self):
        shutil.copytree(FIXTURE, self.folder)
        (self.folder / config.SETTINGS_PATH).write_text("not: finished", encoding="utf-8")
        (self.folder / "registry" / "agents.yaml").unlink()
        (self.folder / config.FORMS_PATH / "review.yml").unlink()
        code, data = self.status("--instance", str(self.folder))
        self.assertEqual((code, data["missing"]), (1, ["registry/agents.yaml", ".github/ISSUE_TEMPLATE/review.yml"]))

    def test_version(self):
        code, out, _err = run_cli(["--version"])
        self.assertEqual(code, 0)
        self.assertRegex(out, r"\Anhctl \d+\.\d+\.\d+\n")
        self.assertIn(str(FIXTURE), out)

    def test_group_is_still_required(self):
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit) as raised:
            run_cli([])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("<group>", err.getvalue())


class ConfigCheckTest(unittest.TestCase):
    """Whether settings, Registry and issue forms fit together."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(os.path.realpath(temp.name)) / "instance"
        shutil.copytree(FIXTURE, self.folder)
        self.addCleanup(config.reset_instance)

    def change(self, path: str, old: str, new: str) -> None:
        target = self.folder / path
        text = target.read_text(encoding="utf-8")
        self.assertIn(old, text)
        target.write_text(text.replace(old, new), encoding="utf-8")

    def problems(self) -> str:
        code, _out, err = run_cli(["--instance", str(self.folder), "config", "check"])
        self.assertEqual(code, 1 if err else 0)
        return err

    def test_no_problem(self):
        self.assertEqual(self.problems(), "")

    def test_problems(self):
        settings, projects, agents, form = str(config.SETTINGS_PATH), "registry/projects.yaml", "registry/agents.yaml", ".github/ISSUE_TEMPLATE/decision.yml"
        operator = "permissions: [create, comment, edit, accept, triage, resolve, relay, register, sync, route]"
        cases = (
            (settings, "  bot: Operator", "  bot: Operator\n  shift: night", "unknown keys (operator.shift)"),
            (settings, "number: 7", "number: 8", "projects must be [example-owner/8]"),
            (settings, "owner: example-owner\nrepository", "owner: someone\nrepository", "assignees must be [someone]"),
            (settings, "global:claude:operator", "global:claude:legacy", "is a former ID. Use global:claude:operator"),
            (settings, "global:claude:operator", "global:claude:other", "is not in registry/agents.yaml"),
            (projects, 'label: "project:app"', 'label: "project:application"', "the label of app must be project:app"),
            (projects, 'coordinator: "global:claude:operator"', "name: Tooling", "as its coordinator (now: none)"),
            (projects, 'coordinator: "app:claude:main"', 'coordinator: "global:claude:operator"', "as its coordinator (now: app, tooling)"),
            (projects, "board_option: app", "board_option: App", "the project options (app, 2000, tooling)"),
            (projects, "  - key: app\n", "  - {key: app, label: \"project:app\", board_option: other}\n  - key: app\n", "the same key is there more than once (app)"),
            (projects, "  - key: app\n", "  - {key: other, label: \"project:App\", board_option: other}\n  - key: app\n", "the same label is there more than once (project:App, project:app)"),
            (projects, "  - key: app\n", "  - {key: other, label: \"project:other\", board_option: APP}\n  - key: app\n", "the same board_option is there more than once (APP, app)"),
            (agents, "agents:\n", "agents:\n  - {id: \"app:claude:main\", project: app}\n", "the same id is there more than once (app:claude:main)"),
            (agents, operator, operator.replace("resolve, ", ""), "lacks these permissions: resolve"),
            (agents, operator, "control_plane: [sync]", "is now called permissions"),
            (agents, "  - id: \"app:claude:api\"\n    project: app", "  - id: \"tooling:claude:api\"\n    project: tooling", "no agents of its own"),
            (form, 'labels: ["type:decision"', 'labels: ["type:review"', "exactly one type label, type:decision"),
            (form, 'labels: ["type:decision"', 'labels: ["type:decision", "type:approval"', "exactly one type label, type:decision"),
            (form, 'labels: ["type:decision"', 'labels: type:decision-obsolete\nformer: ["x"', "a list of label names"),
            (form, 'labels: ["type:decision"', 'labels: 3\nformer: ["x"', "a list of label names"),
            (form, 'labels: ["type:decision"', 'labels: ["type:decision", 3', "a list of label names"),
            (form, '["app", "2000", "tooling"]', "all", "the project options (none)"),
            (form, '["app", "2000", "tooling"]', "{{PROJECT_OPTIONS}}", "slots that were not filled in"),
            (form, 'assignees: ["example-owner"]\n', "", "decision.yml: assignees must be [example-owner]"),
            (form.replace("decision", "approval"), 'assignees: ["example-owner"]\n', "", "approval.yml: assignees must be [example-owner]"),
            (form.replace("decision", "config"), "blank_issues_enabled: false", "blank_issues_enabled: true", "must be false"),
            (agents, operator, "permissions: {sync: false, resolve: false}", "must be a list"),
        )
        for path, old, new, reason in cases:
            with self.subTest(reason=reason):
                before = (self.folder / path).read_text(encoding="utf-8")
                self.change(path, old, new)
                self.assertIn(reason, self.problems())
                (self.folder / path).write_text(before, encoding="utf-8")
        self.assertEqual(self.problems(), "")

    def test_malformed_form_does_not_hide_other_problems(self):
        path = self.folder / ".github" / "ISSUE_TEMPLATE" / "decision.yml"
        text = path.read_text(encoding="utf-8")
        self.change(config.SETTINGS_PATH, "  bot: Operator", "  bot: Operator\n  shift: night")
        for body in ("body: [{id: project, attributes: app}]", "body: [{id: project, attributes: [app]}]", "body: [3, {id: project}]", "body: 3", "body:"):
            with self.subTest(body=body):
                path.write_text(text[:text.index("\nbody:")] + f"\n{body}\n", encoding="utf-8")
                found = self.problems()
                self.assertIn("decision.yml: ", found)
                self.assertIn("operator.shift", found)

    def test_reports_everything_at_once(self):
        (self.folder / config.SETTINGS_PATH).unlink()
        for name in ("request.yml", "config.yml"):
            (self.folder / config.FORMS_PATH / name).unlink()
        found = self.problems()
        self.assertIn("config.yml is missing", found)
        self.assertIn(str(config.SETTINGS_PATH), found)
        self.assertIn("request.yml is missing", found)

    def test_rendered_forms_match(self):
        """config render fills the slots of the forms from the settings and the Registry."""
        for source in sorted((tests.TEMPLATES / "issue-forms" / "en").glob("*.yml")):
            with self.subTest(form=source.name):
                code, out, err = run_cli(["config", "render", str(source)])
                self.assertEqual(code, 0, err)
                self.assertEqual(out, (FIXTURE / config.FORMS_PATH / source.name).read_text(encoding="utf-8"))


class ConfigCommandTest(unittest.TestCase):
    def tearDown(self):
        config.reset_instance()

    def test_show_and_get(self):
        code, out, _err = run_cli(["config", "show", "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["file"], str(SETTINGS))
        self.assertEqual(data["values"]["operator.agent_id"], "global:claude:operator")
        self.assertEqual(run_cli(["config", "get", "repository"])[:2], (0, "example-owner/example-inbox\n"))
        code, _out, err = run_cli(["config", "get", "nope"])
        self.assertEqual(code, 2)
        self.assertIn("unknown key", err)

    def test_runs_without_registry_or_instance(self):
        with mock.patch.dict(os.environ, {"NHCTL_INSTANCE_DIR": "/nonexistent"}):
            config.reset_instance()
            code, _out, err = run_cli(["config", "show"])
        self.assertEqual(code, 1)
        self.assertIn("templates/instance/config/instance.yaml", err)

    def test_self_update_runs_without_instance(self):
        """With missing or broken settings, self-update must still be able to repair them."""
        updater = mock.Mock()
        updater.self_update.return_value = UpdateResult((CheckoutResult("up_to_date", "tool", "/r", "release", before="abc1234"),))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"NHCTL_INSTANCE_DIR": "/nonexistent"}):
            config.reset_instance()
            code = cli.main(["self-update", "--json"], out=out, err=err, updater=updater)
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(json.loads(out.getvalue())["status"], "up_to_date")

    def test_render(self):
        templates = config.TOOL_DIR / "skills" / "needs-human-operator" / "templates"
        code, _out, err = run_cli(["config", "render", str(templates / "nh-hourly-prompt.md")])
        self.assertEqual(code, 1)
        self.assertIn("ITEM", err)
        code, out, _err = run_cli(["config", "render", str(templates / "nh-hourly-prompt.md"), "--set", "ITEM=item 3"])
        self.assertEqual(code, 0)
        self.assertNotIn("{{", out)
        self.assertIn("nhctl --agent global:claude:operator", out)
        self.assertEqual(run_cli(["config", "render", "x", "--set", "ITEM"])[0], 2)

    def test_render_automation_prompts(self):
        """The prompts of the automations need only ITEM and INSTANCE_RULES, where they have those slots. The scripts, documents and
        watch names in them exist."""
        skill = config.TOOL_DIR / "skills" / "needs-human-operator"
        watch_dir = config.load_instance(FIXTURE).values()["paths.watch_dir"]
        prompts = self.prompts()
        self.assertEqual([path.name for path in prompts],
                         [f"nh-{name}-prompt.md" for name in ("agent-wait", "hourly", "issue-watch", "new-issue", "upstream", "webhook")])
        for path in prompts:
            with self.subTest(path=path.name):
                code, out, err = run_cli(["config", "render", str(path), *self.prompt_values(path, "first line\nsecond = line")])
                self.assertEqual(code, 0, err)
                self.assertNotIn("{{", out)
                for name in re.findall(r"scripts/([\w.-]+)", out):
                    self.assertTrue((skill / "scripts" / name).is_file(), name)
                for name in re.findall(r"references/[\w-]+\.md", out):
                    self.assertTrue((skill / name).is_file(), name)
                if "WATCH_DIR" in path.read_text(encoding="utf-8"):
                    self.assertIn(watch_dir + "/", out)
                if "INSTANCE_RULES" in path.read_text(encoding="utf-8"):
                    self.assertIn("first line\nsecond = line", out)

    def test_value_without_a_slot_is_refused(self):
        """No prompt is registered without a rule that was meant to be in it."""
        template = config.TOOL_DIR / "skills" / "needs-human-operator" / "templates" / "nh-hourly-prompt.md"
        code, out, err = run_cli(["config", "render", str(template), "--set", "ITEM=item 3", "--set", "OTHER_RULES=x"])
        self.assertEqual((code, out), (1, ""))
        self.assertIn("OTHER_RULES", err)

    def test_operator_language_changes_only_the_language(self):
        """The language in which the operator bot writes does not change the fixed phrases, and no prompt names a language itself."""
        for path in self.prompts():
            with self.subTest(path=path.name):
                self.assertNotRegex(path.read_text(encoding="utf-8"), "English|Korean|German")
                english, german = self.render(path, ""), self.render(path, "operator.language: German")
                self.assertIn("Write in English everything", english)
                self.assertEqual(english.replace("English", "German"), german)

    def test_only_without_automatic_updates_the_texts_say_so(self):
        """With the default, the prompts and the section for the agents have the text that they had before the setting existed."""
        templates = self.prompts() + [config.TOOL_DIR / "skills" / "needs-human-operator" / "templates" / "agents-md-section.md"]
        with_slot = {"nh-hourly-prompt.md": ("{{NEW_VERSION}}", "", "--new-version"), "agents-md-section.md": (
            "{{WHO_UPDATES}}", "The operator bot updates both every hour before `board sync`, and also right after it sees a change in one of the repositories.",
            "It updates nhctl only when the owner says so (`update.automatic` is false).")}
        for path in templates:
            with self.subTest(path=path.name):
                default, by_hand = self.render(path, ""), self.render(path, "update.automatic: false")
                self.assertEqual(default, self.render(path, "update.automatic: true"))
                self.assertNotIn("update.automatic", default)
                slot, usual, says = with_slot.get(path.name, ("", "", ""))
                if not slot:
                    self.assertEqual(by_hand, default)
                    continue
                with tempfile.TemporaryDirectory() as temp:
                    old = Path(temp) / path.name
                    old.write_text(path.read_text(encoding="utf-8").replace(slot, usual), encoding="utf-8")
                    self.assertEqual(default, self.render(old, ""), "the slot is the only difference")
                self.assertIn(says, by_hand)
                self.assertNotIn("{{", by_hand)

    def test_prompts_have_the_phrases_of_the_issues(self):
        """The phrases that the operator bot looks for in issues, or tells an agent to write, are in the language of the issues."""
        def phrases(texts) -> list:
            return [f"`{texts.relay_fields['decision']}:` and `{texts.conclusion_line}`", f"({texts.request_fields}, {texts.form_requested_by} and so on)",
                    f'the word "{texts.merge_title}" in the title', f"`{texts.waiting_line.format(issue='example-inbox#<n>')}`"]

        for path in self.prompts():
            for name, texts in LANGUAGES.items():
                rendered = self.render(path, f"language: {name}")
                with self.subTest(path=path.name, language=name):
                    self.assertIn(f"Write in {texts.name} everything", rendered)
                    for phrase in phrases(texts):
                        self.assertIn(phrase, rendered)
                    if path.name in ("nh-hourly-prompt.md", "nh-webhook-prompt.md"):
                        self.assertIn(f"the `{texts.form_requested_by}` field", rendered)
                        self.assertIn(f"`{texts.form_requested_by_owner}` means the owner", rendered)
                    for other in LANGUAGES.values():
                        if other is not texts:
                            self.assertFalse([phrase for phrase in phrases(other) if phrase in rendered])

    @staticmethod
    def prompts() -> list:
        return sorted((config.TOOL_DIR / "skills" / "needs-human-operator" / "templates").glob("nh-*-prompt.md"))

    def render(self, path: Path, setting: str) -> str:
        """The prompt, rendered with one more setting (<key>: <value>)."""
        key, _sep, text = setting.partition(": ")
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "instance"
            shutil.copytree(FIXTURE, folder)
            if key:
                settings = folder / config.SETTINGS_PATH
                data = yaml.safe_load(settings.read_text(encoding="utf-8"))
                *parents, name = key.split(".")
                functools.reduce(lambda values, parent: values.setdefault(parent, {}), parents, data)[name] = text
                settings.write_text(yaml.safe_dump(data), encoding="utf-8")
            with mock.patch.dict(os.environ, {"NHCTL_INSTANCE_DIR": str(folder)}):
                config.reset_instance()
                code, out, err = run_cli(["config", "render", str(path), *self.prompt_values(path, "-")])
        self.assertEqual(code, 0, err)
        return out.replace(str(folder), "<instance>")

    @staticmethod
    def prompt_values(path: Path, rules: str) -> list:
        """Values for the slots that a prompt takes with --set."""
        values = {"ITEM": "item 3", "INSTANCE_RULES": rules, "SCOPE": "the project app"}
        slots = config.template_slots(path.read_text(encoding="utf-8"))
        return [part for name, value in values.items() if name in slots for part in ("--set", f"{name}={value}")]


class NoticeTest(unittest.TestCase):
    def test_unknown_setting_prints_notice(self):
        """Every command that reads the settings says so once and goes on."""
        prompt = config.TOOL_DIR / "skills" / "needs-human-operator" / "templates" / "nh-upstream-prompt.md"
        commands = (["--agent", "app:claude:main", "whoami"], ["config", "get", "repository"], ["config", "show"], ["config", "render", str(prompt)], ["self-update"])
        updater = mock.Mock()
        updater.behind_notices.return_value = []
        updater.self_update.return_value = UpdateResult((CheckoutResult("up_to_date", "tool", "/r", "release", before="abc1234"),))
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "instance"
            shutil.copytree(FIXTURE, folder)
            with (folder / config.SETTINGS_PATH).open("a", encoding="utf-8") as handle:
                handle.write("later: 1\n")
            for command in commands:
                with self.subTest(command=command):
                    out, err = io.StringIO(), io.StringIO()
                    code = cli.main(["--instance", str(folder), *command], out=out, err=err, updater=updater)
                    self.assertEqual(code, 0, err.getvalue())
                    self.assertNotEqual(out.getvalue(), "")
                    self.assertEqual(err.getvalue().count("keys that this version does not know (later)"), 1)

    def test_old_agent_id_prints_notice(self):
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["--agent", "global:claude:legacy", "whoami"], out=out, err=err, registry=sample_registry())
        self.assertEqual(code, 0)
        self.assertTrue(out.getvalue().startswith("global:claude:operator\t"))
        self.assertIn("is a former ID", err.getvalue())


if __name__ == "__main__":
    unittest.main()
