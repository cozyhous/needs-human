"""Reading the Registry and finding the Agent ID."""

from __future__ import annotations

import io
import json
import os
import re
import tempfile
import textwrap
import unittest
from pathlib import Path

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import cli
from nhctl.errors import NhctlError, PolicyError
from nhctl.registry import Registry
from tests.helpers import sample_registry


def write_registry(directory: Path, projects: str, agents: str) -> Registry:
    (directory / "projects.yaml").write_text(textwrap.dedent(projects), encoding="utf-8")
    (directory / "agents.yaml").write_text(textwrap.dedent(agents), encoding="utf-8")
    return Registry.load(directory)


class ExampleRegistryTest(unittest.TestCase):
    EXAMPLES = tests.TEMPLATES / "registry"

    def test_example_files_load(self):
        registry = Registry.load(self.EXAMPLES)
        self.assertEqual(registry.tool_project("global:claude:operator").label, "project:needs-human")
        self.assertTrue(registry.agent("global:claude:operator").can("sync"))
        project = registry.project("example")
        self.assertEqual(({repository.new_issues for repository in project.repositories}, project.upstreams), ({"report"}, ()))

    def test_commented_options_in_the_example_work(self):
        """The options that the example has as comments can be read once they are uncommented and the repository names filled in."""
        text = (self.EXAMPLES / "projects.yaml").read_text(encoding="utf-8")
        text = re.sub(r"(?m)^( +)# (?=new_issues:|merge_audit_authors:|merge_audit_exceptions:|upstreams:|  )", r"\1", text)
        for name, value in (("<org>/<project repository>", "org/app"), ("<org>/<engine>", "org/engine"), ("<org>/<platform>", "org/platform"), ("<org>/<db>", "org/db"), ("<GitHub login of the owner>", "octocat")):
            text = text.replace(name, value)
        with tempfile.TemporaryDirectory() as temp:
            registry = write_registry(Path(temp), text, (self.EXAMPLES / "agents.yaml").read_text(encoding="utf-8"))
        project = registry.project("example")
        self.assertEqual(len(project.repositories[0].merge_audit_exceptions), 1)
        self.assertEqual(project.repositories[0].merge_audit_authors, ("octocat",))
        self.assertEqual([upstream.fixed_when for upstream in project.upstreams], [("pr_merged", "issue_completed"), ("release",)])
        found = re.search(project.upstreams[1].pin.pattern, f'a = 1\ndb-engine = {{ git = "x", rev = "{"0a" * 20}" }}\n', re.M)
        self.assertEqual(found.group(1), "0a" * 20)


class SampleRegistryTest(unittest.TestCase):
    def test_fixture_matches_the_registry_in_memory(self):
        """The tests that read files and those that build the Registry in memory see the same projects and agents."""
        loaded, sample = Registry.load(tests.INSTANCE / "registry"), sample_registry()
        self.assertEqual([(p.key, p.label, p.board_option, p.coordinator, dict(p.workspaces)) for p in loaded.projects],
                         [(p.key, p.label, p.board_option, p.coordinator, dict(p.workspaces)) for p in sample.projects])
        self.assertEqual([(a.id, a.project, a.workspace, a.aliases, a.description, a.terminal_title) for a in loaded.agents],
                         [(a.id, a.project, a.workspace, a.aliases, a.description, a.terminal_title) for a in sample.agents])

    def test_bots_need_explicit_agent(self):
        registry = sample_registry()
        with self.assertRaises(PolicyError):
            registry.resolve_agent(None, Path("/nonexistent/bot/home"))
        self.assertEqual(registry.resolve_agent("global:claude:operator", Path("/nonexistent")).id, "global:claude:operator")


class ToolProjectTest(unittest.TestCase):
    """The project for issues about nhctl itself. It has no fixed name: it is the one that the operator bot coordinates."""

    def load(self, *coordinators: str) -> Registry:
        projects = "version: 1\nprojects:\n" + "".join(
            f'  - {{key: p{index}, label: "project:p{index}", board_option: p{index}, coordinator: "{agent}"}}\n' for index, agent in enumerate(coordinators)
        )
        agents = 'version: 1\nagents:\n  - {id: "global:claude:operator", aliases: ["global:claude:old"], project: global}\n  - {id: "global:claude:other", project: global}\n'
        with tempfile.TemporaryDirectory() as temp:
            return write_registry(Path(temp), projects, agents)

    def test_found_by_the_operator(self):
        registry = self.load("global:claude:other", "global:claude:old")
        self.assertEqual(registry.tool_project("global:claude:operator").key, "p1")

    def test_zero_or_several(self):
        for coordinators, names in ((("global:claude:other",), "none"), (("global:claude:operator",) * 2, "p0, p1")):
            with self.subTest(names=names), self.assertRaises(NhctlError) as raised:
                self.load(*coordinators).tool_project("global:claude:operator")
            self.assertIn(f"(now: {names})", str(raised.exception))


class OrcaRepoTest(unittest.TestCase):
    def test_orca_repo_is_optional(self):
        projects = """\
            version: 1
            projects:
              - {key: "a", label: "project:a", board_option: "a", orca: {repo: 42, workspaces: {main: /tmp/a}}}
              - {key: "b", label: "project:b", board_option: "b", orca: {workspaces: {main: /tmp/b}}}
              - {key: "c", label: "project:c", board_option: "c"}
            """
        agents = """\
            version: 1
            agents:
              - {id: "a:claude:main", project: "a", orca: {workspace: main}, permissions: [comment]}
              - {id: "b:claude:main", project: "b", orca: {workspace: main}, permissions: [comment]}
              - {id: "global:claude:operator", project: global, orca: {bot: Operator}, permissions: [sync]}
            """
        with tempfile.TemporaryDirectory() as temp:
            registry = write_registry(Path(temp), projects, agents)
        self.assertEqual([project.orca_repo for project in registry.projects], ["42", None, None])
        out = io.StringIO()
        self.assertEqual(cli.main(["agents", "--json"], out=out, err=io.StringIO(), registry=registry), 0)
        rows = {row["id"]: row for row in json.loads(out.getvalue())}
        self.assertEqual({key: row["orca_repo"] for key, row in rows.items()},
                         {"a:claude:main": "42", "b:claude:main": None, "global:claude:operator": None})
        self.assertEqual(rows["a:claude:main"]["workspace"], "/tmp/a")


class AliasTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.directory = Path(self._temp.name)

    def tearDown(self):
        self._temp.cleanup()

    def registry(self, agents: str) -> Registry:
        projects = """\
            version: 1
            projects:
              - {key: "p", label: "project:p", board_option: "p"}
            """
        return write_registry(self.directory, projects, agents)

    def test_alias_resolves_to_current_agent(self):
        registry = self.registry("""\
            version: 1
            agents:
              - {id: "global:claude:operator", aliases: ["global:claude:old"], project: global, permissions: [sync]}
            """)
        self.assertEqual(registry.agent("global:claude:old").id, "global:claude:operator")
        self.assertEqual(registry.resolve_agent("global:claude:old", Path("/nonexistent")).id, "global:claude:operator")
        self.assertFalse(registry.is_alias("global:claude:operator"))

    def test_alias_must_not_collide(self):
        with self.assertRaises(NhctlError):
            self.registry("""\
                version: 1
                agents:
                  - {id: "p:claude:a", project: p}
                  - {id: "p:claude:b", aliases: ["p:claude:a"], project: p}
                """)

    def test_aliases_must_be_a_list(self):
        with self.assertRaises(NhctlError):
            self.registry("""\
                version: 1
                agents:
                  - {id: "p:claude:a", aliases: "p:claude:old", project: p}
                """)


class ResolveAgentTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(os.path.realpath(self._temp.name))
        (self.root / "reg").mkdir()
        for name in ("main", "main/nested-ws", "api", "shared", "other"):
            (self.root / name).mkdir(parents=True, exist_ok=True)
        self.registry = write_registry(
            self.root / "reg",
            f"""
            version: 1
            projects:
              - key: "app"
                label: "project:app"
                board_option: "app"
                orca:
                  workspaces:
                    main: {self.root}/main
                    nested: {self.root}/main/nested-ws
                    api: {self.root}/api
                    shared: {self.root}/shared
            """,
            """
            version: 1
            agents:
              - id: "app:claude:main"
                project: "app"
                orca: {workspace: main}
                permissions: [create, comment, triage, resolve]
              - id: "app:claude:nested"
                project: "app"
                orca: {workspace: nested}
                permissions: [comment]
              - id: "app:claude:api"
                project: "app"
                orca: {workspace: api}
                permissions: [create, comment]
              - id: "app:claude:one"
                project: "app"
                orca: {workspace: shared}
                permissions: [comment]
              - id: "app:claude:two"
                project: "app"
                orca: {workspace: shared}
                permissions: [comment]
              - id: "global:claude:operator"
                project: global
                orca: {bot: Operator}
                permissions: [sync]
            """,
        )

    def tearDown(self):
        self._temp.cleanup()

    def test_workspace_root_and_subdirectory(self):
        self.assertEqual(self.registry.resolve_agent(None, self.root / "api").id, "app:claude:api")
        (self.root / "api" / "src").mkdir()
        self.assertEqual(self.registry.resolve_agent(None, self.root / "api" / "src").id, "app:claude:api")

    def test_deepest_workspace_wins(self):
        self.assertEqual(self.registry.resolve_agent(None, self.root / "main").id, "app:claude:main")
        self.assertEqual(self.registry.resolve_agent(None, self.root / "main" / "nested-ws").id, "app:claude:nested")

    def test_similar_prefix_does_not_match(self):
        (self.root / "api-extra").mkdir()
        with self.assertRaises(PolicyError):
            self.registry.resolve_agent(None, self.root / "api-extra")

    def test_symlinked_directory_resolves(self):
        link = self.root / "link-to-api"
        link.symlink_to(self.root / "api")
        self.assertEqual(self.registry.resolve_agent(None, link).id, "app:claude:api")

    def test_unknown_directory_refused(self):
        with self.assertRaises(PolicyError):
            self.registry.resolve_agent(None, self.root / "other")

    def test_ambiguous_directory_refused(self):
        with self.assertRaises(PolicyError) as caught:
            self.registry.resolve_agent(None, self.root / "shared")
        self.assertIn("Several agents", str(caught.exception))
        self.assertEqual(self.registry.resolve_agent("app:claude:two", self.root / "shared").id, "app:claude:two")

    def test_explicit_unknown_refused(self):
        with self.assertRaises(PolicyError):
            self.registry.resolve_agent("app:claude:ghost", self.root / "other")

    def test_explicit_conflicting_with_directory_refused(self):
        with self.assertRaises(PolicyError):
            self.registry.resolve_agent("app:claude:main", self.root / "api")
        with self.assertRaises(PolicyError):
            self.registry.resolve_agent("global:claude:operator", self.root / "api")

    def test_explicit_outside_workspaces(self):
        self.assertEqual(self.registry.resolve_agent("global:claude:operator", self.root / "other").id, "global:claude:operator")


class ProjectOptionsTest(unittest.TestCase):
    """The options for repositories and upstreams of a project (new_issues, merge_audit_authors, merge_audit_exceptions, upstreams)."""

    AGENTS = """\
        version: 1
        agents:
          - {id: "app:claude:main", project: app, permissions: [comment]}
          - {id: "app:claude:api", project: app, permissions: [comment]}
          - {id: "web:claude:main", project: web, permissions: [comment]}
        """
    PIN = "{repository: org/db, file: Cargo.toml, pattern: 'rev = \"(.+)\"'}"

    def load(self, options: str, coordinator: str = "app:claude:main") -> Registry:
        head = 'version: 1\nprojects:\n  - {key: web, label: "project:web", board_option: web}\n'
        head += '  - key: app\n    label: "project:app"\n    board_option: app\n'
        head += f'    coordinator: "{coordinator}"\n' if coordinator else ""
        with tempfile.TemporaryDirectory() as temp:
            return write_registry(Path(temp), head + textwrap.indent(textwrap.dedent(options), "    "), self.AGENTS)

    def rows(self, registry: Registry, *args: str) -> list:
        out = io.StringIO()
        self.assertEqual(cli.main(["projects", "--json", *args], out=out, err=io.StringIO(), registry=registry), 0)
        return json.loads(out.getvalue())

    def test_defaults_and_foreign_keys(self):
        """A Registry without the options, and keys that nhctl does not know, are accepted."""
        registry = self.load("""\
            write_back: {repository: org/app, labels: true}
            repositories:
              - {name: org/app, role: App, write_back: true, team: x}
              - {name: org/engine}
              - {role: no name}
              - an entry that is only text
            orca: {repo: app, root: /tmp/app}
            """)
        web, app = self.rows(registry)
        self.assertEqual(web, {"key": "web", "coordinator": None, "repositories": [], "upstreams": []})
        self.assertEqual(app["repositories"], [
            {"name": "org/app", "role": "App", "new_issues": "report", "merge_audit_exceptions": [], "merge_audit_authors": None},
            {"name": "org/engine", "role": "", "new_issues": "report", "merge_audit_exceptions": [], "merge_audit_authors": None},
        ])
        self.assertEqual(app["upstreams"], [])
        out = io.StringIO()
        cli.main(["projects"], out=out, err=io.StringIO(), registry=registry)
        self.assertIn("  repository org/app: new issues report\n", out.getvalue())

    def test_merge_audit_authors(self):
        """The accounts whose pull requests are audited. They count for that repository only; for another one of the project, all pull requests do."""
        registry = self.load("""\
            repositories:
              - {name: org/app, merge_audit_authors: [octocat, Some-Dev, octocat]}
              - {name: org/engine}
            """)
        rows = self.rows(registry, "--project", "app")[0]["repositories"]
        self.assertEqual([row["merge_audit_authors"] for row in rows], [["octocat", "Some-Dev"], None])
        out = io.StringIO()
        cli.main(["projects"], out=out, err=io.StringIO(), registry=registry)
        self.assertIn("repository org/app: new issues report, audited PR authors octocat·Some-Dev\n", out.getvalue())
        self.assertIn("repository org/engine: new issues report\n", out.getvalue())

    def test_options(self):
        registry = self.load(f"""\
            repositories:
              - name: org/app
                new_issues: pr
                merge_audit_exceptions:
                  - {{paths: ["docs/**/*.md"], except_paths: ["docs/plan/**"], condition: Documents that need no outside review}}
            upstreams:
              - {{repository: org/engine}}
              - {{repository: org/cloud, fixed_when: [release, pin_changed], handoff_to: "app:claude:api", pin: {self.PIN}, note: Background}}
            """)
        row = self.rows(registry, "--project", "app")[0]
        self.assertEqual(row["repositories"][0]["new_issues"], "pr")
        self.assertEqual(row["repositories"][0]["merge_audit_exceptions"],
                         [{"paths": ["docs/**/*.md"], "except_paths": ["docs/plan/**"], "condition": "Documents that need no outside review"}])
        self.assertEqual(row["upstreams"], [
            {"repository": "org/engine", "fixed_when": ["pr_merged", "issue_completed"], "handoff_to": "app:claude:main", "pin": None, "note": ""},
            {"repository": "org/cloud", "fixed_when": ["release", "pin_changed"], "handoff_to": "app:claude:api",
             "pin": {"repository": "org/db", "file": "Cargo.toml", "pattern": 'rev = "(.+)"'}, "note": "Background"},
        ])
        out = io.StringIO()
        cli.main(["projects"], out=out, err=io.StringIO(), registry=registry)
        self.assertIn("repository org/app: new issues pr, merge audit exceptions 1", out.getvalue())
        self.assertIn("upstream org/cloud: release, pin_changed → app:claude:api, pin org/db (Cargo.toml)", out.getvalue())

    def test_login_format(self):
        """Whether an account exists is unknown here, but a name that GitHub does not allow is refused. No pull request would match it, and the audit
        would stay empty."""
        options = "repositories: [{{name: org/app, merge_audit_authors: ['{}']}}]"
        for login in ("a", "7", "Some-Dev-2", "a" * 39, "octocat_abc", "octo-cat_abcd1234"):
            with self.subTest(login=login):
                self.assertEqual(self.load(options.format(login)).project("app").repositories[0].merge_audit_authors, (login,))
        for login in ("a" * 40, "a" * 35 + "_corp", "-octocat", "octocat-", "octo--cat", "octo.cat", "_corp", "octocat_", "octocat_ab", "octocat_abcde1234", "octo_cat_corp", "octo cat"):
            with self.subTest(login=login), self.assertRaises(NhctlError) as raised:
                self.load(options.format(login))
            self.assertIn(f"{login} in merge_audit_authors is not a GitHub login", str(raised.exception))

    def test_receiver_may_be_missing(self):
        """The Registry can be read without a coordinator session. When there is nobody to hand a fix to, the operator bot tells the owner."""
        registry = self.load("upstreams: [{repository: org/engine}]", coordinator="")
        self.assertIsNone(self.rows(registry, "--project", "app")[0]["upstreams"][0]["handoff_to"])

    def test_wrong_options_are_refused(self):
        upstream = "upstreams: [{{repository: org/engine, {}}}]"
        exception = "repositories: [{{name: org/app, merge_audit_exceptions: [{{{}}}]}}]"
        authors = "repositories: [{{name: org/app, merge_audit_authors: {}}}]"
        cases = {
            "new_issues must be one of report, pr": "repositories: [{name: org/app, new_issues: plan}]",
            "name must be text that is not empty": "repositories: [{new_issues: pr}]",
            "name must look like owner/name": "repositories: [{name: app, new_issues: pr}]",
            "is an upstream, so its new_issues": "repositories: [{name: Org/Engine, new_issues: pr}]\nupstreams: [{repository: org/engine}]",
            "merge_audit_authors needs at least one GitHub login": authors.format("[]"),
            "To audit all pull requests, delete the key": authors.format(""),
            "merge_audit_authors must be a list": authors.format("octocat"),
            "each entry in merge_audit_authors must be text that is not empty": authors.format("[octocat, 12]"),
            "each entry in paths must be text that is not empty": exception.format("paths: [''], condition: b"),
            "each entry in fixed_when must be text that is not empty": upstream.format("fixed_when: [1]"),
            "@octocat in merge_audit_authors is not a GitHub login": authors.format("['@octocat']"),
            "some-app[bot] in merge_audit_authors is not a GitHub login": authors.format("['some-app[bot]']"),
            "app/some-app in merge_audit_authors is not a GitHub login": authors.format("[app/some-app]"),
            "repository app of app: name must look like owner/name": "repositories: [{name: app, merge_audit_authors: [octocat]}]",
            "merge_audit_exceptions must be a list": "repositories: [{name: org/app, merge_audit_exceptions: {paths: [a]}}]",
            "unknown keys (path)": exception.format("path: [a], condition: b"),
            "paths is required": exception.format("condition: b"),
            "** in paths matches every file": exception.format("paths: [docs/*.md, '**'], condition: b"),
            "**/* in paths matches every file": exception.format("paths: ['**/*'], condition: b"),
            "condition must be text that is not empty": exception.format("paths: [docs/*.md]"),
            "upstreams must be a list": "upstreams: {repository: org/engine}",
            "must look like owner/name": "upstreams: [{repository: engine}]",
            "the same repository is listed twice": "upstreams: [{repository: org/engine}, {repository: Org/Engine}]",
            "unknown keys (comment)": upstream.format("comment: true"),
            "unknown values in fixed_when (released)": upstream.format("fixed_when: [released]"),
            "pin_changed in fixed_when needs a pin": upstream.format("fixed_when: [pin_changed]"),
            "pin is only used when fixed_when has": upstream.format(f"pin: {self.PIN}"),
            "needs a group": upstream.format("fixed_when: [release], pin: {repository: org/db, file: a, pattern: rev}"),
            "a valid regular expression": upstream.format("fixed_when: [release], pin: {repository: org/db, file: a, pattern: '('}"),
            "unknown keys (path, ref)": upstream.format("fixed_when: [release], pin: {repository: org/db, file: a, pattern: '(a)', ref: b, path: c}"),
            "handoff_to of the upstream org/engine is app:claude:none, which is not in agents.yaml": upstream.format("handoff_to: 'app:claude:none'"),
            "handoff_to of the upstream org/engine is web:claude:main, which does not work on this project": upstream.format("handoff_to: 'web:claude:main'"),
        }
        for reason, options in cases.items():
            with self.subTest(reason=reason), self.assertRaises(NhctlError) as raised:
                self.load(options)
            self.assertIn(reason, str(raised.exception))


class TwoProjectsTest(unittest.TestCase):
    """With two projects, every path gives the agent of its project, and nobody can use a name of the other project."""

    def test_each_path_belongs_to_one_project(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(os.path.realpath(temp))
            projects = "version: 1\nprojects:\n"
            agents = "version: 1\nagents:\n"
            for key in ("app", "web"):
                projects += f'  - {{key: {key}, label: "project:{key}", board_option: {key}, orca: {{workspaces: {{main: {root}/{key}, api: {root}/ws/{key}/api}}}}}}\n'
                for role in ("main", "api"):
                    agents += f'  - {{id: "{key}:claude:{role}", project: {key}, orca: {{workspace: {role}}}, permissions: [comment]}}\n'
            for name in ("reg", "app", "web", "ws/app/api/src", "ws/web/api/src", "ws/web/review-1"):
                (root / name).mkdir(parents=True)
            registry = write_registry(root / "reg", projects, agents)
            for key, other in (("app", "web"), ("web", "app")):
                for folder, role in ((root / key, "main"), (root / "ws" / key / "api" / "src", "api")):
                    with self.subTest(folder=str(folder.relative_to(root))):
                        self.assertEqual(registry.resolve_agent(None, folder).id, f"{key}:claude:{role}")
                        with self.assertRaises(PolicyError):
                            registry.resolve_agent(f"{other}:claude:{role}", folder)
            # In a folder next to a registered path the ID is not guessed. --agent gives it.
            with self.assertRaises(PolicyError):
                registry.resolve_agent(None, root / "ws" / "web" / "review-1")
            self.assertEqual(registry.resolve_agent("web:claude:api", root / "ws" / "web" / "review-1").id, "web:claude:api")


class RegistryValidationTest(unittest.TestCase):
    def test_unknown_capability_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(NhctlError):
                write_registry(
                    Path(temp),
                    'version: 1\nprojects:\n  - {key: "app", label: "project:app", board_option: "app"}\n',
                    'version: 1\nagents:\n  - {id: "a:b:c", project: "app", permissions: [decide]}\n',
                )

    def test_old_permissions_key_is_an_error(self):
        """If it were ignored, the agent would have no permissions at all."""
        with tempfile.TemporaryDirectory() as temp, self.assertRaises(NhctlError) as raised:
            write_registry(
                Path(temp),
                'version: 1\nprojects:\n  - {key: "app", label: "project:app", board_option: "app"}\n',
                'version: 1\nagents:\n  - {id: "a:b:c", project: "app", control_plane: [comment]}\n',
            )
        self.assertIn("is now called permissions", str(raised.exception))

    def test_permissions_must_be_a_list_of_names(self):
        """Reading the keys of `resolve: false` as permissions would grant what was meant to be denied."""
        for value in ("{resolve: false}", "resolve", "[resolve, 1]", "", "false"):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as temp, self.assertRaisesRegex(NhctlError, "must be a list"):
                write_registry(
                    Path(temp),
                    'version: 1\nprojects:\n  - {key: "app", label: "project:app", board_option: "app"}\n',
                    f'version: 1\nagents:\n  - id: "a:b:c"\n    project: "app"\n    permissions: {value}\n',
                )

    def test_agent_project_must_exist(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(NhctlError):
                write_registry(
                    Path(temp),
                    'version: 1\nprojects:\n  - {key: "app", label: "project:app", board_option: "app"}\n',
                    'version: 1\nagents:\n  - {id: "a:b:c", project: "9999", permissions: [comment]}\n',
                )

    def test_version_required(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(NhctlError):
                write_registry(Path(temp), "projects: []\n", "agents: []\n")


if __name__ == "__main__":
    unittest.main()
