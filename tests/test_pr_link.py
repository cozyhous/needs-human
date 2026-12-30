"""The full link to the pull request in an Approval or Decision about one: what is recognized, creating, editing, requesting a decision, forms."""

from __future__ import annotations

import io
import unittest

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, cli, commands
from nhctl.errors import PolicyError

from tests.helpers import FakeRest, labels_for, make_context, make_issue

URL = "https://github.com/example-org/app/pull/12"
LINKED = f"### Action to approve\n\n- Pull request: {URL}\n- Action: mark it ready and merge it"


def refused(title, text, **kwargs) -> bool:
    try:
        body.check_pr_link(title, text, **kwargs)
    except PolicyError:
        return True
    return False


def approval(title="Merge PR #12", text="- Target: example-org/app#12", kind="approval", **kwargs):
    rendered = body.render(body.Header(agent="app:claude:main"), text)
    return make_issue(1, labels_for(kind=kind, **kwargs), title=title, body=rendered)


class DetectionTest(unittest.TestCase):
    def test_pr_mention_without_link_is_refused(self):
        for text in (
            "Merge PR #12",
            "Merge PR(#12)",
            "The login fix, PR example-org/app#12",
            "PR `example-org/app#12`",
            "The web PR #12",
            "pull request #12",
            "github.com/example-org/app/pull/12",
            "### Merge PR #12",
            "PRs #12 and #13",
            "Pull Requests #12, #13",
            "see pull #12",
            "PR\n#12",
            "**PR** #12",
            "PR __#12__",
            "__PR #12__",
            "__PR__ #12",
            "PR ~~#12~~ #99",
            "[PR #12](https://example.com)",
        ):
            with self.subTest(text=text):
                self.assertTrue(refused("Login fix", text))
                self.assertFalse(refused("Login fix", f"{text}\n\n{URL}"))

    def test_title_with_number_and_pr_or_merge_is_refused(self):
        for title in ("#12 login fix, PR ready", "Approve merging example-org/app#12", "app #12 to be merged: login", "app #12 MERGE", "Merging app #12", "[app]PR #12", "[app]Merge #12", "PR #12[hotfix]", "[app] PR #12", "`app`PR #12", "Merge [#12]", "PR __#12__", "__PR #12__", "Merge _#12_", "__Merge__ app#12"):
            with self.subTest(title=title):
                self.assertTrue(refused(title, "Text"))
                self.assertFalse(refused(title, LINKED))

    def test_number_to_merge_needs_its_own_link(self):
        other = "https://github.com/example-org/app/pull/99"
        for title in ("Approve merging example-org/app#12", "Merge #12", "example-org/app#12: merge", "example-org/app#12 is ready to merge", "Merge of the PR app#12", "Merge app#12 and app#99", "Merging app #12", "Merge (app#12)", "Merge `app#12`", "Should we merge app #12", "Merge the login fix in app#12", "app#12 - merge", "Merge both #12 and issue #3",
                      "app#12 can now be merged", "Merge app#12 after issue #3"):
            with self.subTest(title=title):
                self.assertTrue(refused(title, f"Merged before: {other}"))
                self.assertFalse(refused(title, f"Target: {URL}\nMerged before: {other}"))
        for title in ("Merge app#12 and app#99", "Merge app#99, app#12", "PRs #12 and #99", "Merge PR #12 and PR #99", "app#12 & app#99: merge", "Approve pull requests #12 and #99",
                      "Merge app#12 + app#99", "Merge app #12 and app #99", "Merge app #12, app #99", "PR #12, #99", "pull/12 and pull/99 are ready", "Merge app#12 & #99",
                      "PRs `#12` and `#99`", "PR (#12) & (#99)", "Merge #12 & (#99)", "Merge **#12**, **#99**", "Merge PRs [#12] and [#99]", "Pull requests#12 and #99", "Merge example-org/app #12 and example-org/app #99", "Merge PR #12 and #99[fix]", "PRs [#12, #99]", "[hotfix]#12 and #99 to merge"):
            for links, expected in ((URL, True), (other, True), (f"{URL} {other}", False)):
                with self.subTest(title=title, links=links):
                    self.assertEqual(refused(title, links), expected)
        # Whatever joins the numbers, the one in front is not the name of a repository.
        for title in ("PR #12/PR #99", "PR#12/PR#99", "PR example-org/app#12/PR#99", "Merge #12/#99", "Merge app#12/app#99", "#12/#99 to merge", "PR Nos.#12, #99", "PR Nos.#12 and #99", "PR Nos. #12 and #99", "PR numbers #12 and #99", "PR numbers#12, #99", "PR Nos#12 and #99", "PR merge-#12, #99", "PR #12.PR #99", "PR #12-PR #99", "app/PR#12, PR#99"):
            for links, expected in ((URL, True), (other, True), (f"{URL} {other}", False)):
                with self.subTest(title=title, links=links):
                    self.assertEqual(refused(title, links), expected)
            if "PR" in title:
                self.assertTrue(refused("Review", title), title)
        for text in ("PR merge-#12", "PR No.#12", "PR number-#12", "PR #12PR"):
            self.assertTrue(refused("Review", text), text)
            self.assertTrue(refused(text, other), text)
        for title in ("#12PR ready", "app#12PR: login fix"):
            self.assertTrue(refused(title, "Text"), title)
        # The number may be the issue that the pull request is for.
        for title in ("example-org/app#12 login fix, PR ready", "PR ready to merge: the login fix (#12)", "Merge the login fix for #12", "Merge the fix, see #12", "PR #99: login fix (#12), merge"):
            with self.subTest(title):
                self.assertFalse(refused(title, f"Target: {other}"))

    def test_link_leads_to_the_repository_in_the_title(self):
        for title in ("Merge example-org/app#12", "Merge app#12", "PR example-org/app#12", "https://github.com/example-org/app/pull/12", "Merge example-org/app #12", "PR example-org/app #12", "example-org/app #12: merge"):
            for link, expected in ((URL, False), (URL.replace("app", "App"), False), ("https://github.com/example-org/another/pull/12", True), (f"{URL}/../99", True), (f"[PR]({URL}/%2e%2E/99)", True), (f"{URL}/commits/0a1b2c", False), (f"{URL}/files/0a1b..2c3d#diff-1", False), (f"{URL}/", False), (f"[PR]({URL}/./files/../../99)", True), (f"{URL}/files/../commits", True), (f"{URL}/files?path=/../a", False), (URL.replace("/app/", "/../"), True), ("[PR](" + URL.replace("example-org", "..") + ")", True), (URL.replace("example-org", "."), True), (f"{URL}old", True), (f"{URL}3", True), (f"{URL}-old", True)):
                with self.subTest(title=title, link=link):
                    self.assertEqual(refused(title, link), expected)
        self.assertFalse(refused("Merge PR #12", "https://github.com/example-org/another/pull/12"))
        for title in ("Merge PR#12", "Merge pull#12", "Merge pr #12", "Merge PRs#12", "Merge pull request#12", "Pull requests#12", "PR-#12: login fix", "Merge PR -#12", "PR --#12", "PR_#12", "PR.#12", "Pull request-#12", "Merge-#12", "Merge -#12", "PR No.#12", "PR no. #12", "PR number #12", "PR No#12", "PR number#12", "PR (no#12)", "Merge#12", "Merge No#12", "Merge No. #12", "PRs/#12", "PR _#12", "[PR]-app#12", "PR -example-org/app#12",
                      "PR #12_login fix", "Merge #12_login", "login fix -PR#12", "login-PR#12", "login_PR#12", "[app]-PR#12"):
            self.assertFalse(refused(title, URL), title)
            self.assertTrue(refused(title, URL.replace("12", "99")), title)
        for title in ("Merge example-org/app #12", "PR example-org/app #12", "PRs example-org/app #12 and example-owner/app #12"):
            self.assertTrue(refused(title, "https://github.com/example-owner/app/pull/12"), title)
        self.assertFalse(refused("PRs example-org/app #12 and example-owner/app #12", f"{URL} https://github.com/example-owner/app/pull/12"))
        for title in ("PR No#12 and No#13", "Merge No#12 and No#13", "PR No. #12 and No. #13", "PR number#12, number#13"):
            self.assertTrue(refused(title, URL), title)
            self.assertFalse(refused(title, f"{URL} {URL.replace('12', '13')}"), title)
        for title in ("PR example-org/app: #12", "PR example-org/app - #12", "PR \u2014 example-org/app #12", "PR: example-org/app (#12)", "Merge example-org/app, #12", "PR example-org/app \u2192 #12", "PR example-org/app. #12"):
            for link, expected in ((URL, False), (URL.replace("/app/", "/web/"), True), (URL.replace("/app/", "/web/").replace("12", "99"), True), (URL.replace("12", "99"), True)):
                with self.subTest(title=title, link=link):
                    self.assertEqual(refused(title, link), expected)
        # A word with a slash in front of the number may also be a branch, but an owner may be named "fix" or "test" too.
        for title, name in (("Merge fix/login #12", "fix/login"), ("PR test/app #12", "test/app"), ("PRs docs/app #12 and example-org/app #12", "docs/app")):
            with self.assertRaisesRegex(PolicyError, f"If {name} is not a repository, do not write it directly in front of the number"):
                body.check_pr_link(title, URL)
        self.assertFalse(refused("PR test/app #12", URL.replace("example-org", "test")))
        for title in ("Merge PR #12 (fix/login)", "Merge #12 from fix/login"):
            self.assertFalse(refused(title, URL), title)
            self.assertTrue(refused(title, URL.replace("12", "99")), title)
        for name in ("no", "number"):
            self.assertFalse(refused(f"PR example-org/{name}#12", URL.replace("/app/", f"/{name}/")), name)
            self.assertTrue(refused(f"PR example-org/{name}#12", URL), name)
        for name in ("__init__", "app_", "_app", "a_b"):
            self.assertFalse(refused(f"Merge {name}#12", f"https://github.com/example-org/{name}/pull/12"), name)
            self.assertTrue(refused(f"Merge {name}#12", URL), name)
        self.assertTrue(refused("Use the address", "PR example-org/app #12"))
        # The name in front of a mark may be a repository. Match the PR number in the title. If only the body mentions a PR, require a link
        # to any PR.
        for name in ("frontend-", "api.", "repo_", "a-b-", "app/"):
            shown = name.rstrip("-./")
            with self.subTest(name=name):
                self.assertTrue(refused(f"PR {name}#12", URL.replace("12", "99")))
                self.assertFalse(refused(f"PR {name}#12", f"https://github.com/example-org/{shown}/pull/12"))
                self.assertTrue(refused(f"Merge {name}#12", URL.replace("12", "99")))
                self.assertTrue(refused("Review", f"PR {name}#12"))
        with self.assertRaisesRegex(PolicyError, "Add https://github.com/<org>/fix/pull/12 to the body.* If fix is not a repository, do not write it directly in front of the number"):
            body.check_pr_link("PR: fix-#12", URL)
        self.assertTrue(refused("Review", "The __PR__#12 and _PR #13_"))
        self.assertTrue(refused("Merge _#12", URL.replace("12", "99")))
        for name in ("release-pr", "app_PR", "web-pull"):
            self.assertFalse(refused(f"PR example-org/{name}#12", f"https://github.com/example-org/{name}/pull/12"), name)
            self.assertTrue(refused(f"PR example-org/{name}#12", URL), name)
        for title in ("Merge PR-tools#12", "Merge pull-tools#12", "PR-tools#12 is ready to merge"):
            name = "PR-tools" if "PR" in title else "pull-tools"
            self.assertFalse(refused(title, f"https://github.com/example-org/{name}/pull/12"), title)
            self.assertTrue(refused(title, URL), title)
        with self.assertRaises(PolicyError) as caught:
            body.check_pr_link("Merge example-org/app#12 and web#3", "Text")
        self.assertIn("Add https://github.com/example-org/app/pull/12, https://github.com/<org>/web/pull/3 to the body", str(caught.exception))
        self.assertIn('If #12 is something else, name it in the title, such as "issue #12", and leave "PR" and "merge" out of the title.', str(caught.exception))
        self.assertFalse(refused("Handle issue example-org/app#12 and task web#3", "Text"))
        # With a link to the pull request, or when the title names it, naming the other number is enough.
        with self.assertRaisesRegex(PolicyError, 'If #13 is something else, name it in the title, such as "issue #13"[.]$'):
            body.check_pr_link("Merge PR #12 and #13", "Text")
        self.assertFalse(refused("Merge PR #12 and issue #13", URL))
        with self.assertRaisesRegex(PolicyError, 'If #13 is something else, name it in the title, such as "issue #13"[.]$'):
            body.check_pr_link("Merge app#12 and #13", URL)
        self.assertFalse(refused("Merge app#12 and issue #13", URL))

    def test_merge_of_something_else_passes(self):
        for title in ("Merge work requests #1 and #2", "Comment on example-org/merge-tools#12", "Update merge-tools for example-org/app#12", "Merge two duplicate issues #1 and #2", "Merge account #3 into #4", "Merge the issues example-org/app#1, #2 and #3", "Merge customers #3 & #4", "Merge options #1 + #2", "Issues #1 and #2: merge", "Merge two duplicate issues (#1 and #2)"):
            with self.subTest(title=title):
                self.assertFalse(refused(title, "Text"))
        # Next to a pull request, or when something else is merged, any link to a pull request is needed.
        for title in ("PR for issue #12 is ready", "Open a PR for issue #12?", "PR: login fix (issue #12)", "PR for customers #3 and #4", "Merge the fix for issue #12", "Merge the login fix, issue #12", "Merge: issue #12 login fix", "Merge the fix for issues #1 and #2", "Merge issue #12", "Merge step #2", "Approve merging issues #1 and #2", "Issues #1 and #2 ready to merge"):
            with self.subTest(title=title):
                with self.assertRaisesRegex(PolicyError, 'If it is not about a pull request, leave "PR" and "merge" out of the title.'):
                    body.check_pr_link(title, "Text")
                self.assertFalse(refused(title, URL.replace("12", "99")))
        self.assertTrue(refused("Merge app#12 after issue #3", "Text"))

    def test_text_not_about_a_pr_passes(self):
        cases = (
            ("Post a comment on example-org/app#7", "- Target: issue example-org/app#7"),
            ("Deploy to dev", "Related: example-org/app#7, example-inbox#3"),
            ("Merge after example-inbox#30?", "Text"),
            ("example-org/app#7: emergency contact", "Text"),
            ("Upgrade the engine", "PR 1 is the server, PR 2 the app"),
            ("Split the PR?", "Split the PR into two"),
            ("Restart the server", "SPR #12"),
            ("Pull the data for customer #12", "Text"),
            ("Should we pull order #3 forward?", "Text"),
        )
        for title, text in cases:
            with self.subTest(title=title):
                self.assertFalse(refused(title, text))

    def test_title_number_needs_its_own_link(self):
        other = "https://github.com/example-org/app/pull/99"
        self.assertTrue(refused("Merge PR #12", f"Merged before: {other}"))
        self.assertFalse(refused("Merge PR #12", f"Merged before: {other}\nTarget: {URL}"))
        self.assertFalse(refused("Deploy to dev", f"Deploy after PR #12. The PR for it: {other}"))

    def test_link_that_cannot_be_clicked_does_not_count(self):
        for text in (f"<!-- {URL} -->", f"<!--\n{URL}\n-->", f"`{URL}`", f"```\n{URL}\n```", f"~~~\n```\n{URL}\n~~~", f"Example:\n\n    {URL}",
                     f"- ```\n  {URL}\n  ```", f"> ~~~\n> {URL}\n> ~~~", f"``{URL}``", f"`` ` {URL}``", f"<code>{URL}</code>", f"<pre>\n{URL}\n</pre>",
                     f"[{URL}](https://github.com/example-org/app/pull/99)", f"[ref]: {URL}", f"{URL}.old", f"{URL}~test", URL.replace("12", "1<!-- x -->2"), f"![PR]({URL})", f"[PR][ref]",
                     f"[]({URL})", f"[ ]({URL})", f"<a href='{URL}'></a>", f"<a href=\"{URL}\">PR</a>", f"<a title=\"href='{URL}'\" href=\"{URL.replace('12', '99')}\">PR</a>", f"<a href=\"{URL.replace('12', '99')}\">{URL}</a>", f"| PR |\n| --- |\n| text | [PR]({URL}) |", f"| PR |\n| --- |\n| text |{URL}", f"Text\n|\n{URL}|x", f"![<{URL}>](a.png)", f"{URL}\u3042", f"({URL})\u3042", f"|a|{URL}|", f"{URL}|x", f"<details>\n[PR](<{URL}>)\n</details>", f"<details>\n[PR][ref]\n</details>\n\n[ref]: {URL}",
                     f"a|b\n-|-\na|[open][pull\nrequest]|b\n\n[pull request]: {URL}", f"[open]({URL[:-1]}&#50)", f"<{URL[:-1]}&#50;>", f"[open]({URL[:-1]}&#50;)", f"{URL[:-1]}&#50;"):
            with self.subTest(text=text):
                self.assertTrue(refused("Merge PR #12", text))
                # What the message asks for works, whatever stands around it.
                self.assertFalse(refused("Merge PR #12", f"{text}\n\n{URL}\n\n{text}"))
        for text in (f"> {URL}", f"[PR]({URL})", f"{URL}/files", f"{URL}.", f"{URL}#issuecomment-1", f"<{URL}>", f"## {URL}", f"[PR][ref]\n\n[ref]: {URL}", f"{URL} <a href=\"https://example.com\">CI</a>", f"{URL}?w=1", f"**{URL}**", f"`merge` {URL}", f"- PRs\n    - {URL}", f"1. PRs\n\n   {URL}",
                     f"<details>\n<summary>Target</summary>\n{URL}\n</details>", f"| PR |\n| --- |\n| {URL} |", f"|a|b|\n|-|:-:|\n|a|{URL}|", f"<details>\n[PR]({URL})\n</details>", f"<details>\n\n[PR](<{URL}>)\n\n</details>", f"[![CI](a.png)]({URL})", f"{URL} \u3042"):
            with self.subTest(text=text):
                self.assertFalse(refused("Merge PR #12", text))

    def test_hint_when_the_address_is_there(self):
        hint = "Put it on a line of its own, as plain text, with an empty line before and after it."
        for title, text, expected in (("Merge PR #12", f"`{URL}`", True), ("Merge app#12", f"{URL}\u3042", True), ("Merge PR #12", f"<a href='{URL}'>PR</a>", True), ("Login fix, PR ready (#12)", f"|{URL}|", True), ("Login fix", f"PR #12: `{URL}`", True),
                                      ("Merge PR #12", URL.replace("12", "99"), False), ("Merge web#12", f"`{URL}`", False), ("Merge PR #12", "Text", False), ("Login fix", "PR #12", False)):
            with self.subTest(title=title, text=text), self.assertRaises(PolicyError) as caught:
                body.check_pr_link(title, text)
            self.assertEqual(hint in str(caught.exception), expected, (title, text))

    def test_mention_in_comment_code_or_quote_is_ignored(self):
        for text in ("<!-- PR #12 -->", "```\nPR #12\n```", "> PR #12", "`PR #12`", "Write `PR #12`.", "<code>PR #12</code>", "> ### PR #12", "~~PR #12~~", "PR ~~#12~~", "[release](https://example.com 'PR #12')", "![PR #12](https://example.com/a.png)"):
            with self.subTest(text=text):
                self.assertFalse(refused("Deploy to dev", text))

    def test_message_shows_expected_form(self):
        with self.assertRaises(PolicyError) as caught:
            body.check_pr_link("Merge PR #12", "Text")
        self.assertIn("https://github.com/<org>/<repo>/pull/12", str(caught.exception))
        self.assertIn("an issue of example-inbox", str(caught.exception))


class CreateTest(unittest.TestCase):
    def create(self, kind, title, text):
        rest = FakeRest()
        context, _out, _created = make_context(rest)
        commands.issue_create(context, kind, "app", "P1", False, title, text)
        return rest

    def test_approval_and_decision_about_pr_need_link(self):
        for kind in ("approval", "decision"):
            with self.subTest(kind=kind):
                rest = FakeRest()
                context, _out, _created = make_context(rest)
                with self.assertRaises(PolicyError):
                    commands.issue_create(context, kind, "app", "P1", False, "Merge PR #12", "example-org/app#12")
                self.assertEqual(rest.calls + rest.writes, [])
                self.assertTrue(self.create(kind, "Merge PR #12", LINKED).writes)

    def test_decision_mentioning_pr_as_background_passes(self):
        self.assertTrue(self.create("decision", "Name of the public address", "PR #12 added the choice of the server").writes)
        with self.assertRaises(PolicyError):
            self.create("approval", "Use the public address", "PR #12 added the choice of the server")

    def test_other_types_are_not_checked(self):
        for kind in ("discussion", "review", "request"):
            with self.subTest(kind=kind):
                self.assertTrue(self.create(kind, "Look at PR #12", "PR #12").writes)


class EditTest(unittest.TestCase):
    def edit(self, issue, **kwargs):
        rest = FakeRest([issue])
        context, _out, _created = make_context(rest)
        try:
            commands.issue_edit(context, 1, reason="Cleaned up", **kwargs)
        except PolicyError:
            self.assertEqual(rest.writes, [])
            raise
        return rest

    def test_title_and_body_after_edit_are_checked_together(self):
        with self.assertRaises(PolicyError):
            self.edit(approval(title="Deploy to dev", text="Text"), title="Merge PR #12")
        with self.assertRaises(PolicyError):
            self.edit(approval(text=LINKED), text="A text without the link")
        self.assertEqual(self.edit(approval(text=LINKED), title="Merge PR #12 (urgent)").issues[1].title, "Merge PR #12 (urgent)")
        self.assertIn(URL, self.edit(approval(), text=LINKED).issues[1].body)

    def test_unchanged_edit_is_not_refused(self):
        self.assertEqual(self.edit(approval(), title="Merge PR #12").writes, [])


class DecisionRequestTest(unittest.TestCase):
    def test_issue_without_link_is_refused_with_edit_hint(self):
        for call in (
            lambda context: commands.decision_request(context, 1, f"Summary {URL}"),
            lambda context: commands.status_set(context, 1, "needs-human"),
        ):
            rest = FakeRest([approval()])
            context, _out, _created = make_context(rest)
            with self.assertRaises(PolicyError) as caught:
                call(context)
            self.assertIn("nhctl issue edit 1", str(caught.exception))
            self.assertEqual(rest.writes, [])

    def test_summary_naming_pr_needs_link(self):
        rest = FakeRest([approval(text=LINKED)])
        context, _out, _created = make_context(rest)
        with self.assertRaises(PolicyError) as caught:
            commands.decision_request(context, 1, "Please approve merging PR #12")
        self.assertIn("summary (--body)", str(caught.exception))
        self.assertEqual(rest.writes, [])
        commands.decision_request(context, 1, f"Please approve merging PR #12: {URL}")
        self.assertIn("status:needs-human", rest.issues[1].labels)

    def test_request_without_summary_passes(self):
        rest = FakeRest([approval(text=LINKED)])
        context, _out, _created = make_context(rest)
        commands.decision_request(context, 1)
        self.assertIn("status:needs-human", rest.issues[1].labels)

    def test_work_request_question_is_not_checked(self):
        rest = FakeRest([approval(kind="request", status="in-progress")])
        context, _out, _created = make_context(rest)
        commands.decision_request(context, 1, "Should we split PR #12?")
        self.assertIn("status:needs-human", rest.issues[1].labels)


class TemplateTest(unittest.TestCase):
    def template(self, kind):
        out = io.StringIO()
        self.assertEqual(cli.main(["issue", "template", "--type", kind], out=out, err=io.StringIO()), 0)
        return out.getvalue()

    def test_templates_show_full_pr_link(self):
        for kind in ("approval", "decision", "discussion", "review", "request"):
            with self.subTest(kind=kind):
                text = self.template(kind)
                self.assertIn("https://github.com/<org>/<repo>/pull/<number>", text)
                self.assertNotIn("<org>/<repo>#", text)
        self.assertIn("- Pull request: https://github.com/<org>/<repo>/pull/<number>", self.template("approval"))

    def test_template_hint_is_neither_mention_nor_link(self):
        text = self.template("approval")
        self.assertFalse(refused("Deploy to dev", text))
        self.assertTrue(refused("Merge PR #12", text))


if __name__ == "__main__":
    unittest.main()
