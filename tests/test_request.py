"""Work requests (type:request): filing, routing, accepting, closing with a result, rules for the status, Registry, sync."""

from __future__ import annotations

import importlib.util
import os
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, commands
from nhctl.errors import NhctlError, PolicyError
from nhctl.labels import check_agent_transition
from nhctl.registry import Registry
from nhctl.sync import SnapshotEntry, SyncPlanner

from tests.helpers import (
    BOARD_OPTIONS,
    BOT,
    OWNER,
    FakeRest,
    board_item,
    labels_for,
    make_comment,
    make_context,
    make_issue,
    sample_registry,
)

ATTENTION = Path(__file__).resolve().parent.parent / "skills" / "needs-human-operator" / "scripts" / "nh_hourly_attention.py"
TASK = "### Task\n\nWrite a script that cleans up the logs\n\n### Done when\n\nThe script and how to use it are in a pull request"


def request_issue(number=1, status="ready", to=None, author=BOT, form_receiver=None, project="app", **kwargs):
    """A work request. By the App it has a header of nhctl (with To), by the owner the body of the form."""
    if author == BOT:
        text = body.render(body.Header(agent="app:claude:main", to=to), TASK)
    else:
        text = f"### Project\n\n{project}\n\n### Receiving agent\n\n{form_receiver or '_No response_'}\n\n{TASK}"
    return make_issue(number, labels_for(kind="request", status=status, project=project), body=text, author=author, **kwargs)


def marked(comment_id, agent, mark, to=None, text="Record"):
    header = body.Header(agent=agent, to=to, ref="example-inbox#1", marks=(mark,))
    return make_comment(comment_id, BOT, body.render(header, text))


class TransitionTest(unittest.TestCase):
    def test_request_states(self):
        for target in ("draft", "ready", "in-progress", "needs-human", "resolved"):
            check_agent_transition("request", "draft", "open", target)
        for target in ("open", "discussing", "decided"):
            with self.subTest(target=target), self.assertRaises(PolicyError):
                check_agent_transition("request", "open", "open", target)

    def test_request_statuses_are_only_for_requests(self):
        for kind in ("decision", "discussion", "review", "approval"):
            for target in ("draft", "ready", "in-progress"):
                with self.subTest(kind=kind, target=target), self.assertRaises(PolicyError):
                    check_agent_transition(kind, "open", "open", target)


class CreateTest(unittest.TestCase):
    def test_request_with_receiver(self):
        rest = FakeRest()
        context, _out, _created = make_context(rest)
        commands.issue_create(context, "request", "app", "P2", False, "Clean up the logs", TASK, to="app:claude:api")
        _kind, _title, text, labels, assignees = rest.writes[0]
        self.assertEqual(body.parse_header(text).to, "app:claude:api")
        self.assertIn("type:request", labels)
        self.assertEqual(assignees, [])

    def test_receiver_rules(self):
        cases = [
            ("decision", "app:claude:api", NhctlError),  # --to is only for work requests
            ("request", "2000:claude:main", PolicyError),  # another project
            ("request", "global:codex:reporter", PolicyError),  # without the permission accept
            ("request", "app:claude:ghost", PolicyError),  # not in the Registry
        ]
        for kind, to, error in cases:
            with self.subTest(kind=kind, to=to):
                rest = FakeRest()
                context, _out, _created = make_context(rest)
                with self.assertRaises(error):
                    commands.issue_create(context, kind, "app", "P2", False, "Title", TASK, to=to)
                self.assertEqual(rest.writes, [])


class RouteTest(unittest.TestCase):
    def route(self, issue, comments=(), **kwargs):
        rest = FakeRest([issue], {1: list(comments)})
        context, out, _created = make_context(rest, agent="global:claude:operator")
        receiver = commands.request_route(context, 1, **kwargs)
        return rest, receiver, out.getvalue()

    def test_defaults_to_project_coordinator(self):
        rest, receiver, out = self.route(request_issue(author=OWNER))
        self.assertEqual(receiver.id, "app:claude:main")
        header = body.parse_header(rest.writes[-1][2])
        self.assertEqual((header.to, header.marks), ("app:claude:main", (body.MARK_REQUEST_ROUTE,)))
        self.assertIn("the project's coordinator session", rest.writes[-1][2])
        self.assertIn("terminal title app-main", out)

    def test_named_receiver_from_form_or_header(self):
        _rest, receiver, _out = self.route(request_issue(author=OWNER, form_receiver="app:claude:api"))
        self.assertEqual(receiver.id, "app:claude:api")
        _rest, receiver, _out = self.route(request_issue(to="app:claude:api"))
        self.assertEqual(receiver.id, "app:claude:api")

    def test_explicit_choice_with_reason(self):
        rest, receiver, _out = self.route(request_issue(author=OWNER), to="app:claude:api", reason="It changes the API contract")
        self.assertEqual(receiver.id, "app:claude:api")
        self.assertIn("Why this agent: It changes the API contract", rest.writes[-1][2])

    def test_coordinator_assigns_within_its_project(self):
        route = marked(5, "global:claude:operator", body.MARK_REQUEST_ROUTE, to="app:claude:main")
        rest = FakeRest([request_issue(author=OWNER)], {1: [route]})
        context, _out, _created = make_context(rest, agent="app:claude:main")
        receiver = commands.request_route(context, 1, to="app:claude:api", reason="Work on the API")
        self.assertEqual(receiver.id, "app:claude:api")
        # After it was sent again, the new receiving agent accepts it.
        context, _out, _created = make_context(rest, agent="app:claude:api")
        commands.request_accept(context, 1)
        self.assertIn("status:in-progress", rest.issues[1].labels)

    def test_route_needs_route_capability_or_coordinator_and_request_type(self):
        rest = FakeRest([request_issue()])
        context, _out, _created = make_context(rest, agent="app:claude:api")
        with self.assertRaises(PolicyError):
            commands.request_route(context, 1)
        rest = FakeRest([make_issue(1, labels_for(kind="decision"))])
        context, _out, _created = make_context(rest, agent="global:claude:operator")
        with self.assertRaises(PolicyError):
            commands.request_route(context, 1)
        self.assertEqual(rest.writes, [])


class AcceptTest(unittest.TestCase):
    def test_named_receiver_accepts(self):
        route = marked(5, "global:claude:operator", body.MARK_REQUEST_ROUTE, to="app:claude:api")
        rest = FakeRest([request_issue(author=OWNER)], {1: [route]})
        context, out, _created = make_context(rest, agent="app:claude:api")
        commands.request_accept(context, 1, "I will start today.")
        self.assertIn("status:in-progress", rest.issues[1].labels)
        header = body.parse_header(rest.writes[0][2])
        self.assertEqual((header.agent, header.marks), ("app:claude:api", (body.MARK_REQUEST_ACCEPT,)))
        self.assertIn("I will start today.", rest.writes[0][2])
        self.assertIn("In Progress", out.getvalue())

    def test_other_agent_cannot_take_a_routed_request(self):
        route = marked(5, "global:claude:operator", body.MARK_REQUEST_ROUTE, to="app:claude:api")
        rest = FakeRest([request_issue(author=OWNER)], {1: [route]})
        context, _out, _created = make_context(rest, agent="app:claude:main")
        with self.assertRaises(PolicyError):
            commands.request_accept(context, 1)
        self.assertEqual(rest.writes, [])

    def test_unnamed_request_any_project_agent(self):
        rest = FakeRest([request_issue(author=OWNER)])
        context, _out, _created = make_context(rest, agent="app:claude:api")
        commands.request_accept(context, 1)
        self.assertIn("status:in-progress", rest.issues[1].labels)
        rest = FakeRest([request_issue(author=OWNER)])
        context, _out, _created = make_context(rest, agent="2000:claude:main")
        with self.assertRaises(PolicyError):
            commands.request_accept(context, 1)

    def test_already_accepted_and_reroute(self):
        accepted = marked(5, "app:claude:main", body.MARK_REQUEST_ACCEPT)
        rest = FakeRest([request_issue(status="in-progress")], {1: [accepted]})
        context, _out, _created = make_context(rest, agent="app:claude:api")
        with self.assertRaises(PolicyError):
            commands.request_accept(context, 1)
        # When the operator bot sends it to another agent, that one accepts it.
        rerouted = marked(6, "global:claude:operator", body.MARK_REQUEST_ROUTE, to="app:claude:api")
        rest = FakeRest([request_issue(status="in-progress")], {1: [accepted, rerouted]})
        context, _out, _created = make_context(rest, agent="app:claude:api")
        commands.request_accept(context, 1)
        self.assertEqual(body.parse_header(rest.writes[0][2]).agent, "app:claude:api")

    def test_accept_twice_is_a_no_op(self):
        accepted = marked(5, "app:claude:main", body.MARK_REQUEST_ACCEPT)
        rest = FakeRest([request_issue(status="in-progress")], {1: [accepted]})
        context, out, _created = make_context(rest, agent="app:claude:main")
        self.assertIsNone(commands.request_accept(context, 1))
        self.assertEqual(rest.writes, [])
        self.assertIn("you have already accepted", out.getvalue())

    def test_closed_or_not_a_request(self):
        for issue in (request_issue(status="resolved", state="closed", state_reason="completed"), make_issue(1, labels_for())):
            with self.subTest(labels=issue.labels):
                rest = FakeRest([issue])
                context, _out, _created = make_context(rest)
                with self.assertRaises(PolicyError):
                    commands.request_accept(context, 1)


class ResolveTest(unittest.TestCase):
    def setUp(self):
        self.accepted = marked(5, "app:claude:main", body.MARK_REQUEST_ACCEPT)

    def test_acceptor_resolves_with_result(self):
        rest = FakeRest([request_issue(status="in-progress")], {1: [self.accepted]})
        context, _out, _created = make_context(rest, agent="app:claude:main")
        commands.status_set(context, 1, "resolved", "Result: merged PR example-org/app#12, the README says how to use it")
        self.assertEqual((rest.issues[1].state, rest.issues[1].state_reason), ("closed", "completed"))
        self.assertIn("status:resolved", rest.issues[1].labels)

    def test_result_is_required(self):
        rest = FakeRest([request_issue(status="in-progress")], {1: [self.accepted]})
        context, _out, _created = make_context(rest, agent="app:claude:main")
        with self.assertRaises(NhctlError):
            commands.status_set(context, 1, "resolved", "")

    def test_only_acceptor_or_operator(self):
        rest = FakeRest([request_issue(status="in-progress")], {1: [self.accepted]})
        context, _out, _created = make_context(rest, agent="app:claude:api")
        with self.assertRaises(PolicyError):
            commands.status_set(context, 1, "resolved", "Result")
        rest = FakeRest([request_issue()])
        context, _out, _created = make_context(rest, agent="app:claude:main")
        with self.assertRaises(PolicyError):  # nobody has accepted it yet
            commands.status_set(context, 1, "resolved", "Result")
        self.assertEqual(rest.writes, [])

    def test_operator_may_move_back_to_in_progress(self):
        rest = FakeRest([request_issue(status="needs-human")], {1: [self.accepted]})
        context, _out, _created = make_context(rest, agent="global:claude:operator")
        commands.status_set(context, 1, "in-progress", "The owner answered, so the work goes on")
        self.assertIn("status:in-progress", rest.issues[1].labels)


class AgentsTest(unittest.TestCase):
    def test_list_shows_description_and_coordinator(self):
        context, out, _created = make_context(FakeRest())
        rows = commands.agents_list(context, project_key="app")
        ids = [row["id"] for row in rows]
        self.assertIn("app:claude:api", ids)
        self.assertNotIn("2000:claude:main", ids)
        self.assertIn("app:claude:main (coordinator session)\tCoordinates and assigns work\tapp-main\t/nonexistent/w/app", out.getvalue())
        self.assertEqual(next(row for row in rows if row["id"] == "app:claude:api")["description"], "APIs and contracts")


class RegistryTest(unittest.TestCase):
    def write(self, projects: str, agents: str) -> Registry:
        directory = Path(self._temp.name)
        (directory / "projects.yaml").write_text(textwrap.dedent(projects), encoding="utf-8")
        (directory / "agents.yaml").write_text(textwrap.dedent(agents), encoding="utf-8")
        return Registry.load(directory)

    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self._temp.cleanup()

    def test_coordinator_and_description(self):
        registry = self.write(
            """\
            version: 1
            projects:
              - {key: "p", label: "project:p", board_option: "p", coordinator: "p:claude:main"}
            """,
            """\
            version: 1
            agents:
              - id: "p:claude:main"
                project: p
                description: "  Coordinates and assigns work  "
                orca: {workspace: main, terminal_title: p-main}
                permissions: [accept]
            """,
        )
        self.assertEqual(registry.project("p").coordinator, "p:claude:main")
        agent = registry.agent("p:claude:main")
        self.assertEqual((agent.description, agent.terminal_title), ("Coordinates and assigns work", "p-main"))

    def test_coordinator_must_exist_and_cover_project(self):
        for coordinator in ("p:claude:ghost", "q:claude:main"):
            with self.subTest(coordinator=coordinator), self.assertRaises(NhctlError):
                self.write(
                    f"""\
                    version: 1
                    projects:
                      - {{key: "p", label: "project:p", board_option: "p", coordinator: "{coordinator}"}}
                      - {{key: "q", label: "project:q", board_option: "q"}}
                    """,
                    """\
                    version: 1
                    agents:
                      - {id: "q:claude:main", project: q}
                    """,
                )


class SyncTest(unittest.TestCase):
    def planner(self, rest):
        return SyncPlanner(
            schema=sample_registry().label_schema(),
            board_options={key: frozenset(values) for key, values in BOARD_OPTIONS.items()},
            fetch_comments=rest.list_comments,
            fetch_issue=rest.get_issue,
            fetch_events=rest.list_events,
            project_answers={"app": "app"},
        )

    def test_closed_request_is_resolved(self):
        issue = request_issue(status="in-progress", state="closed", state_reason="completed", closed_by=OWNER)
        rest = FakeRest([issue])
        plan = self.planner(rest).plan(issue, board_item(1, status="In Progress", kind="Request", project="app", priority="P1"), None)
        self.assertEqual(plan.label_changes["status"][1], "Resolved")

    def test_in_progress_on_other_types_is_reverted(self):
        fields = {"status": "Open", "kind": "Decision", "project": "app", "priority": "P1", "blocking": None}
        issue = make_issue(1, labels_for(status="open"))
        rest = FakeRest([issue])
        previous = SnapshotEntry(item_id="ITEM_1", fields=dict(fields), state="open", state_reason=None)
        moved = board_item(1, **dict(fields, status="In Progress"))
        plan = self.planner(rest).plan(issue, moved, previous)
        self.assertNotIn("status", plan.label_changes)
        self.assertEqual(plan.board_changes.get("status"), ("In Progress", "Open"))
        self.assertTrue(any("In Progress" in comment.text for comment in plan.comments))


class UnroutedRequestsTest(unittest.TestCase):
    @staticmethod
    def load():
        spec = importlib.util.spec_from_file_location("nh_hourly_attention", ATTENTION)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_lists_open_requests_without_route_or_accept(self):
        module = self.load()
        issues = [
            {"number": 1, "comments": 0, "labels": [{"name": "type:request"}, {"name": "status:ready"}]},
            {"number": 2, "comments": 1, "labels": [{"name": "type:request"}, {"name": "status:ready"}]},
            {"number": 3, "comments": 0, "labels": [{"name": "type:request"}, {"name": "status:in-progress"}]},
            {"number": 4, "comments": 0, "labels": [{"name": "type:decision"}, {"name": "status:open"}]},
            {"number": 5, "comments": 2, "labels": [{"name": "type:request"}, {"name": "status:ready"}]},
            {"number": 6, "comments": 1, "labels": [{"name": "type:request"}, {"name": "status:ready"}]},
        ]
        comments = {
            "repos/a/b/issues/2/comments?per_page=100&page=1": [
                {"user": {"login": "needs-human-app[bot]", "type": "Bot"}, "body": "<!-- needs-human:v1 request-route -->\nAgent    x\n"}
            ],
            "repos/a/b/issues/6/comments?per_page=100&page=1": [
                {"user": {"login": "needs-human-app[bot]", "type": "Bot"}, "body": "<!-- cpctl:v1 request-accept -->\nAgent    x\n"}
            ],
            "repos/a/b/issues/5/comments?per_page=100&page=1": [
                {"user": {"login": "someone", "type": "User"}, "body": "<!-- needs-human:v1 request-route -->\nImitation"},
                {"user": {"login": "other-app[bot]", "type": "Bot"}, "body": "<!-- needs-human:v1 request-route -->\nImitation"},
            ],
        }

        def fake(path):
            if path.startswith("repos/a/b/issues?"):
                return issues
            return comments[path]

        settings = {"repository": "a/b", "owner": "o", "github_app.bot_login": "needs-human-app[bot]"}
        with mock.patch.object(module.WATCH, "_config", settings), mock.patch.object(module, "_gh_json", side_effect=fake):
            self.assertEqual(module.unrouted_requests(), [1, 5])

    def test_attention_takes_the_app_from_the_settings_only(self):
        """An environment variable that names another account must not make its marks count, nor keep those of the App from counting."""
        module = self.load()
        present, former = "needs-human-app[bot]", "former-app[bot]"
        settings = {"repository": "a/b", "owner": "o", "github_app.bot_login": present}
        issues = [{"number": 1, "comments": 1, "labels": [{"name": "type:request"}, {"name": "status:ready"}]}]
        for mark in ("request-route", "request-accept"):
            for author, expected in ((present, []), (former, [1])):
                comment = {"user": {"login": author, "type": "Bot"}, "body": f"<!-- needs-human:v1 {mark} -->\nAgent    x\n"}
                with self.subTest(mark=mark, author=author), mock.patch.dict(os.environ, {"NH_GITHUB_APP_BOT_LOGIN": former}), mock.patch.object(module.WATCH, "_config", settings), \
                        mock.patch.object(module, "_gh_json", side_effect=lambda path, comment=comment: issues if path.startswith("repos/a/b/issues?") else [comment]):
                    self.assertEqual(module.unrouted_requests(), expected)


if __name__ == "__main__":
    unittest.main()
