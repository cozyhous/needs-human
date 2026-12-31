"""`nhctl setup`: the App, its key and its installation. Every secret of the fake GitHub is another random value, and all of them are looked for afterwards."""

import base64
import copy
import os
import subprocess
import unittest
import urllib.parse
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import config
from nhctl.setup import app, keychain
from nhctl.setup.manifest import LocalServer

from tests.setup_world import AFTER, BEFORE, LOST, Killed, SetupCase

ITEM = ("alice", "needs-human-app-key")


class AppCase(SetupCase):
    """An instance that needs its App next."""

    def setUp(self):
        super().setUp()
        self.install_until("forms")

    def app_there(self, name="alice-needs-human", **more):
        """An App that somebody has made, with the file of its key."""
        found = self.world.add_app(name, **more)
        self.file.write_bytes(self.world.app_key(found))
        return found

    def refuses(self, *args, says):
        code, out, err = self.nhctl("setup", *args)
        self.assertEqual(code, 1, out)
        self.assertRegex(err, says)
        return err

    def values(self):
        return tuple(self.settings()["github_app"][key] for key in ("app_id", "slug"))

    def finish(self):
        """The rest of the way, as the agent and the owner go it."""
        self.apply("app") if self.plan("app")[0] else None
        self.nhctl("setup", "confirm", "app-private", "--yes")
        self.assertEqual(self.state("app"), "done", self.report("app"))


class MakeTest(AppCase):
    def test_makes_the_app_and_keeps_the_key(self):
        code, out, err = self.nhctl("setup", "app")
        self.assertEqual((code, err), (0, ""), out)
        made, = self.world.apps.values()
        self.assertEqual(self.values(), (str(made["id"]), "alice-needs-human"))
        self.assertEqual(base64.b64decode(self.world.keychain[ITEM]), made["keys"][0])
        action, manifest = self.world.form
        self.assertTrue(action.startswith("https://github.com/settings/apps/new?state="))
        self.assertEqual({key: value for key, value in manifest.items() if key not in ("redirect_url", "description")}, {
            "name": "alice-needs-human", "url": "https://github.com/alice/inbox", "public": False,
            "default_permissions": {"issues": "write", "metadata": "read"}, "default_events": ["issues", "issue_comment"]})
        self.world.thread.join()
        self.assertIn("The App is ready", self.world.last_page)
        self.finish()
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_app_of_an_organization(self):
        self.world.repository()["full_name"] = "example-org/inbox"
        text = (self.world.folder / "config" / "instance.yaml").read_text(encoding="utf-8").replace("alice/inbox", "example-org/inbox")
        (self.world.folder / "config" / "instance.yaml").write_text(text, encoding="utf-8")
        self.git("remote", "set-url", "origin", "https://github.com/example-org/inbox.git")
        self.git("commit", "--quiet", "-am", "move")
        subprocess.run(["git", "-C", str(self.world.folder), "push", "--quiet", str(self.world.repository("example-org/inbox")["bare"]), "main"], check=True)
        owner = self.world.home / ".local/state/needs-human"
        for path in owner.rglob("*.json"):
            path.write_text(path.read_text(encoding="utf-8").replace("alice/inbox", "example-org/inbox"), encoding="utf-8")
        for path in owner.rglob("repository*"):
            path.write_text("example-org/inbox\n", encoding="utf-8")
        self.world.browser = lambda url: self.world.make_app(url, owner="example-org")
        code, out, err = self.nhctl("setup", "app")
        self.assertEqual((code, err), (0, ""), out)
        pages = f"https://github.com/organizations/{'example-org'}/settings/apps"
        self.assertTrue(self.world.form[0].startswith(f"{pages}/new?state="))
        self.assertIn(f"{pages}/alice-needs-human", str(self.report("app")["person"]))

    def test_only_with_a_terminal(self):
        self.world.terminal = False
        for args in (("app",), ("app", "--manual"), ("import-key", self.file)):
            self.refuses(*args, says="for a person in a terminal")
        self.assertEqual(self.world.apps, {})

    def test_answers_that_do_not_count(self):
        """The right one that comes after them still does."""
        def browser(url):
            made, back = self.world.submit(url)
            page = urllib.parse.urlsplit(url)
            code = urllib.parse.parse_qs(urllib.parse.urlsplit(back).query)["code"][0]
            wrong = (
                (back.replace("state=", "state=x"), None, 400), (back.split("&state=")[0], None, 400), (back + "&state=x", None, 400), (back.replace(code, "a/../b"), None, 400),
                (f"http://{page.netloc}/other/created?{back.split('?')[1]}", None, 404), (back, "localhost:1", 404), (back, "evil.example.com", 404), (url + "nothing", None, 404), (url + "?x=1", None, 404),
            )
            seen = [self.world.get(address, host)[0] for address, host, _status in wrong]
            seen_post = self.world.get(back, method="POST")[0]
            first, second = self.world.get(back), self.world.get(back)
            self.seen = (seen, [status for _address, _host, status in wrong], seen_post, first[0], second[0], dict(first[2]))
            self.world.get(urllib.parse.urljoin(url, first[2]["Location"]))

        self.world.browser = browser
        code, out, err = self.nhctl("setup", "app")
        self.assertEqual((code, err), (0, ""), out)
        self.world.thread.join()
        seen, expected, post, first, second, headers = self.seen
        self.assertEqual((seen, post, first, second), (expected, 404, 303, 410))
        self.assertNotIn("?", headers["Location"])
        self.assertEqual((headers["Cache-Control"], headers["Referrer-Policy"]), ("no-store", "no-referrer"))
        self.assertTrue(all("Do not copy the address" in page for page in self.world.pages if "does not belong" in page or "No answer is taken" in page))

    def test_settings_that_change_while_the_browser_waits(self):
        """The key would go into the item of other settings. It is not kept then, and the change stays."""
        path = self.world.folder / "config" / "instance.yaml"
        text = path.read_text(encoding="utf-8")
        changed = text.replace("service: needs-human-app-key", "service: another-key")
        self.assertNotEqual(changed, text)

        def browser(url):
            path.write_text(changed, encoding="utf-8")
            self.world.make_app(url)

        self.world.browser = browser
        self.refuses("app", says="Somebody has changed .*config/instance.yaml while this command ran. It stays as it is now, and the key was not kept")
        self.assertEqual((self.world.keychain, path.read_text(encoding="utf-8")), ({}, changed))
        self.assertEqual(len(self.world.apps), 1, "the App is there, and its page can make another key")

    def test_link_that_comes_while_the_browser_waits(self):
        """With the same text at the other end: the ID of the App would be written there."""
        path = self.world.folder / "config" / "instance.yaml"
        elsewhere = self.world.home / "elsewhere"
        for place, says in ((path, "is not an ordinary file"), (path.parent, "is a link or no folder")):
            with self.subTest(place=place.name):
                self.setUp()

                def browser(url, place=place):
                    place.rename(elsewhere)
                    place.symlink_to(elsewhere)
                    self.world.make_app(url)

                self.world.browser = browser
                text = path.read_bytes()
                self.refuses("app", says=f"{says}.*The key was not kept")
                self.assertEqual((self.world.keychain, path.read_bytes()), ({}, text))
                # And it does not begin like that.
                self.world.browser = lambda url: self.fail("the browser was opened")
                self.refuses("app", says=says)

    def test_other_branch(self):
        """At the same commit, so no text differs. The ID of the App could not be committed there."""
        file, text = self.world.folder / "config" / "instance.yaml", (self.world.folder / "config" / "instance.yaml").read_bytes()
        self.git("switch", "--quiet", "-c", "mine")
        made = self.app_there("another")
        self.world.browser = lambda url: self.fail("the browser was opened")
        for args in (("app",), ("app", "--manual"), ("import-key", self.file, "--app-id", made["id"])):
            self.refuses(*args, says="is on the branch mine now. Setup works on main only")
        self.git("switch", "--quiet", "main")

        def browser(url):
            self.git("switch", "--quiet", "mine")
            self.world.make_app(url)

        self.world.browser = browser
        err = self.refuses("app", says="is on the branch mine now.*The key was not kept")
        self.assertIn("nhctl setup import-key <that file> --app-id <App ID>", err)
        self.assertEqual((file.read_bytes(), self.world.keychain, len(self.world.apps)), (text, {}, 2))
        # Back on main, the App that was made gets another key and is used.
        self.git("switch", "--quiet", "main")
        found = next(item for item in self.world.apps.values() if item is not made)
        self.file.write_bytes(self.world.app_key(found))
        self.assertEqual(self.nhctl("setup", "import-key", self.file, "--app-id", found["id"])[0], 0)
        self.finish()

    def test_commit_that_comes_while_the_browser_waits(self):
        def browser(url):
            self.git("commit", "--quiet", "--allow-empty", "-m", "mine")
            self.world.make_app(url)

        self.world.browser = browser
        self.refuses("app", says="Somebody has changed .* while this command ran")
        self.assertEqual(self.world.keychain, {})

    def test_nobody_comes_back(self):
        self.world.browser = lambda url: None
        with mock.patch.object(app, "WAIT", 0.2):
            err = self.refuses("app", says="No answer came from GitHub. First look whether the App alice-needs-human")
        self.assertIn("nhctl setup app --again", err)
        self.assertEqual(self.report("app")["facts"], ["setup started to make the App alice-needs-human at 2030-01-31T09:00:00Z"])

    def test_the_app_may_be_there_already(self):
        """After a try whose end nobody saw, no second App is made without a look."""
        def leaves(url):
            self.made, _back = self.world.submit(url)

        self.world.browser = leaves
        with mock.patch.object(app, "WAIT", 0.5):
            self.refuses("app", says="No answer came")
        self.refuses("app", says="First look whether the App alice-needs-human .* is on https://github.com/settings/apps")
        self.assertEqual(len(self.world.apps), 1)
        self.file.write_bytes(self.world.app_key(self.made))
        code, out, err = self.nhctl("setup", "import-key", self.file, "--app-id", self.made["id"])
        self.assertEqual((code, err), (0, ""), out)
        self.finish()
        self.assertEqual(len(self.world.apps), 1)
        self.refuses("app", says="The settings have the App with the ID")

    def test_again_makes_another_one(self):
        self.world.browser = lambda url: None
        with mock.patch.object(app, "WAIT", 0.1):
            self.refuses("app", says="No answer came")
        self.world.browser = self.world.make_app
        self.assertEqual(self.nhctl("setup", "app", "--again")[0], 0)
        self.finish()

    def test_what_github_gives_is_wrong(self):
        for more, says in (({"owner": "example-org"}, "in the account example-org, not in alice"),
                           ({"permissions": {"issues": "write", "metadata": "read", "contents": "write"}}, "other permissions than it needs .contents: write")):
            with self.subTest(more=more):
                self.setUp()
                self.world.browser = lambda url, more=more: self.world.make_app(url, **more)
                self.refuses("app", says=says)
                self.assertEqual((self.world.keychain, self.values()), ({}, ("<App ID>", "<app-slug>")))
                self.world.thread.join()
                self.assertIn("did not work to the end", self.world.last_page)

    def test_events_that_github_did_not_take(self):
        self.world.browser = lambda url: self.world.make_app(url, events=[])
        self.assertEqual(self.nhctl("setup", "app")[0], 0)
        self.finish()

    def test_code_that_github_does_not_know(self):
        real = self.world.submit

        def submit(url, **more):
            made, back = real(url, **more)
            self.world.codes.clear()
            return made, back

        self.world.submit = submit
        self.refuses("app", says="GitHub did not give the new App .HTTP 404.*First look whether the App")
        self.assertEqual(self.world.keychain, {})

    def test_item_that_is_there_before(self):
        for text in ("c29tZXRoaW5n", base64.b64encode(self.world.app_key(self.world.add_app("other"))).decode()):
            self.world.keychain[ITEM] = text
            self.refuses("app", says="Choose a name that is not used yet")
            self.assertEqual((self.world.keychain[ITEM], len(self.world.apps), self.values()[0]), (text, 1, "<App ID>"))
            self.assertIsNone(getattr(self.world, "thread", None), "no browser was opened")

    def test_item_that_appears_while_the_app_is_made(self):
        """ID, slug and the new name of the item get into one commit, and the same App gets its key."""
        other = base64.b64encode(self.world.app_key(self.world.add_app("other"))).decode()
        self.world.meanwhile.append(("/usr/bin/open", lambda: None))

        def browser(url):
            self.world.keychain[ITEM] = other
            self.world.make_app(url)

        self.world.browser = browser
        err = self.refuses("app", says="with another key. Setup never replaces or deletes one")
        self.assertIn("No second App is needed", err)
        made = next(item for item in self.world.apps.values() if item["slug"] == "alice-needs-human")
        self.assertEqual((self.world.keychain, self.values()), ({ITEM: other}, (str(made["id"]), "alice-needs-human")))
        before = self.git("rev-parse", "HEAD")
        out = self.done("settings", "--set", "github_app.keychain.service=second-key")
        self.assertEqual(self.git("rev-list", "--count", f"{before}..HEAD"), "1", out)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.file.write_bytes(self.world.app_key(made))
        code, out, err = self.nhctl("setup", "import-key", self.file)
        self.assertEqual((code, err), (0, ""), out)
        self.finish()
        self.assertEqual((len(self.world.apps), self.world.keychain[ITEM], len(self.world.keychain)), (2, other, 2))

    def test_keychain_that_fails(self):
        self.world.security = "refuses"
        err = self.refuses("app", says="The Keychain has not taken the item")
        self.assertRegex(err, "Generate a private key.*import-key <that file>. No second App is needed")
        self.world.security = "works"
        made, = self.world.apps.values()
        self.file.write_bytes(self.world.app_key(made))
        self.assertEqual(self.nhctl("setup", "import-key", self.file)[0], 0)
        self.finish()

    def test_keychain_that_complains_and_stores(self):
        self.world.security = "complains"
        self.assertEqual(self.nhctl("setup", "app")[0], 0)
        self.finish()

    def test_new_app_that_is_not_known_everywhere_yet(self):
        real, asked = self.world._as_app, []

        def slow(method, path, authorization):
            if path == "/app":
                asked.append(path)
            return (401, {"message": "Not yet"}) if path == "/app" and len(asked) < 3 else real(method, path, authorization)

        self.world._as_app = slow
        self.assertEqual(self.nhctl("setup", "app")[0], 0)

    def test_every_write(self):
        """Stopped before each write, and with a lost answer. Then the way that the texts say. In the end there is one App with one key in the Keychain."""
        kept = self.base.with_name("start-app")
        state = self.keep(kept)
        self.addCleanup(self.restore, kept, state)
        self.assertEqual(self.nhctl("setup", "app")[0], 0)
        journal = list(self.world.journal)
        self.assertIn("app POST conversions", journal)
        for number, what in enumerate(journal, 1):
            for how in (BEFORE, AFTER, LOST) if what.startswith(("app", "security")) else (BEFORE, AFTER):
                with self.subTest(write=f"{number} {what}", how=how):
                    self.restore(kept, state)
                    self.world.stop = (number, how)
                    try:
                        self.nhctl("setup", "app")
                    except Killed:
                        pass
                    self.world.thread = self.world.thread.join(20) if getattr(self.world, "thread", None) else None
                    self.world.stop = None
                    known, _out = self.plan("app")
                    if known is None and self.state("app") == "for a person" and "import-key" in str(self.report("app")["person"]):
                        made = next(iter(self.world.apps.values()), None)
                        if made is None:
                            self.assertEqual(self.nhctl("setup", "app", *(["--again"] if number > 1 or how == AFTER else []))[0], 0)
                        else:
                            self.file.write_bytes(self.world.app_key(made))
                            options = ("--app-id", made["id"]) if self.values()[0].startswith("<") else ()
                            code, out, err = self.nhctl("setup", "import-key", self.file, *options)
                            self.assertEqual((code, err), (0, ""), out)
                    self.finish()
                    self.assertEqual((len(self.world.apps), len(self.world.keychain), self.git("status", "--porcelain")), (1, 1, ""))

    def test_unknown_error_in_every_part(self):
        """An error of a library could have a secret in its text."""
        secret = "gh" + "s" * 60
        self.world.secrets.add(secret)
        for target, name in ((app, "_note_app"), (app, "_ask"), (keychain, "load"), (keychain, "store"), (config, "API_URL")):
            with self.subTest(name=name):
                self.setUp()
                with mock.patch.object(target, name, side_effect=ValueError(secret)) if name != "API_URL" else mock.patch("tests.setup_world.FakeTools.request", side_effect=ValueError(secret)):
                    self.refuses("app", says="The reason is not shown")
                self.world.thread.join()


class ImportTest(AppCase):
    def test_app_that_somebody_made(self):
        made = self.app_there("Our App")
        self.refuses("import-key", self.file, says="The settings have no App yet.*Keep the file")
        spaced = self.world.home / "my key.pem"
        spaced.write_bytes(self.file.read_bytes())
        self.assertIn(f"nhctl setup import-key '{spaced}' --app-id <App ID>", self.refuses("import-key", spaced, says="no App yet"))
        spaced.unlink()
        code, out, err = self.nhctl("setup", "import-key", self.file, "--app-id", made["id"])
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn(f"Delete this file now, and nothing else. This deletes it at once, without the trash: rm {self.file}\n", out)
        self.assertEqual((self.values(), self.file.exists()), ((str(made["id"]), "our-app"), True))
        self.finish()
        journal = len(self.world.journal)
        code, out, err = self.nhctl("setup", "import-key", self.file)
        self.assertEqual((code, err, self.world.journal[journal:]), (0, "", []), "the same key again changes nothing")

    def test_manual_way(self):
        code, out, err = self.nhctl("setup", "app", "--manual")
        self.assertEqual((code, err), (0, ""))
        address = next(line.strip() for line in out.splitlines() if "settings/apps/new" in line)
        values = urllib.parse.parse_qs(urllib.parse.urlsplit(address).query)
        self.assertEqual({key: value for key, value in values.items() if key != "description"}, {
            "name": ["alice-needs-human"], "url": ["https://github.com/alice/inbox"], "public": ["false"], "webhook_active": ["false"],
            "issues": ["write"], "metadata": ["read"], "events[]": ["issues", "issue_comment"]})
        made = self.app_there()
        self.assertEqual(self.nhctl("setup", "import-key", self.file, "--app-id", made["id"])[0], 0)
        self.finish()

    def test_wrong_keys_change_nothing(self):
        made, other = self.app_there(), self.world.add_app("other")
        foreign = self.world.add_app("foreign", owner="example-org")
        good = self.file.read_bytes()
        cases = (
            (good, other["id"], "GitHub does not accept this key for the App with the ID"),
            (self.world.app_key(foreign), foreign["id"], "belongs to example-org, not to alice"),
            (b"no key at all " + self.world.secret().encode(), made["id"], "no private RSA key"),
            (good[: len(good) // 2], made["id"], "no private RSA key"),
        )
        before = self.snapshot()["files"]
        for content, number, says in cases:
            with self.subTest(says=says):
                self.file.write_bytes(content)
                self.refuses("import-key", self.file, "--app-id", number, says=f"{says}.*Keep the file")
                self.file.write_bytes(good)
                self.assertEqual((self.snapshot()["files"], self.world.keychain), (before, {}))
        self.refuses("import-key", self.world.home / "none.pem", "--app-id", made["id"], says="is not there")
        self.world.keychain[ITEM] = base64.b64encode(self.world.app_key(other)).decode()
        self.refuses("import-key", self.file, "--app-id", made["id"], says="with another key.*Keep the file")
        self.assertEqual(self.snapshot()["files"], before)

    def test_other_app_than_in_the_settings(self):
        made = self.app_there()
        self.assertEqual(self.nhctl("setup", "import-key", self.file, "--app-id", made["id"])[0], 0)
        self.refuses("import-key", self.file, "--app-id", made["id"] + 1, says="The settings have the App with the ID")

    def test_settings_that_somebody_changes(self):
        """Nothing is made whose ID could not be committed afterwards."""
        with (self.world.folder / "config" / "instance.yaml").open("a", encoding="utf-8") as out:
            out.write("# mine\n")
        self.refuses("app", says="has changes that are not of this step")
        self.app_there()
        self.refuses("import-key", self.file, "--app-id", 1, says="has changes that are not of this step")

    def test_settings_that_change_while_github_answers(self):
        made = self.app_there()
        path = self.world.folder / "config" / "instance.yaml"
        real = self.world.request

        def request(*args):
            path.write_text(path.read_text(encoding="utf-8").replace("service: needs-human-app-key", "service: another-key"), encoding="utf-8")
            return real(*args)

        self.world.request = request
        self.refuses("import-key", self.file, "--app-id", made["id"], says="Somebody has changed .* while this command ran.*Keep the file")
        self.assertEqual(self.world.keychain, {})

    def test_key_that_was_deleted_on_github(self):
        self.install_until("app")
        made, = self.world.apps.values()
        made["keys"].clear()
        report = self.report("app")
        self.assertEqual(report["state"], "for a person")
        self.assertIn("GitHub does not accept this key", report["facts"][0])

    def test_app_with_a_new_name(self):
        self.install_until("app")
        made, = self.world.apps.values()
        made["slug"] = "renamed"
        self.done("app")
        self.assertEqual(self.values(), (str(made["id"]), "renamed"))

    def test_name_of_the_item(self):
        self.done("settings", "--set", "github_app.keychain.service=my item")
        self.refuses("app", says="may only have letters, digits")

    def test_key_that_is_too_long(self):
        made = self.app_there()
        with mock.patch.object(keychain, "LINE_LIMIT", 100):
            self.refuses("import-key", self.file, "--app-id", made["id"], says="too long.*Keep the file")
        self.assertEqual(self.world.keychain, {})


class InstallationTest(AppCase):
    def setUp(self):
        super().setUp()
        self.install_until("app")
        self.app, = self.world.apps.values()
        self.inbox = self.world.repository()

    def person(self, says):
        report = self.report("installation")
        self.assertEqual(report["state"], "for a person", report)
        self.assertRegex(" ".join(report["person"]), says)

    def test_what_a_person_has_to_correct(self):
        self.person("click Install, choose alice, \"Only select repositories\" and alice/inbox")
        other = self.world.add_repository("alice/diary")
        for more, repositories, says in (
            ({}, (), "GitHub names no repository.*When only this installation uses the App: open .*click Save.*or nobody is sure, change nothing there. Make an App"),
            ({}, (other,), "other repositories than alice/inbox: alice/diary. .*do not take them away from it. Make an App for this installation alone"),
            ({}, (self.inbox, other), "other repositories than alice/inbox: alice/diary. .*do not take them away from it. Make an App for this installation alone"),
            ({"repository_selection": "all"}, (), "other repositories than alice/inbox: alice/diary. .*do not take them away from it. Make an App for this installation alone"),
            ({"permissions": {"issues": "read", "metadata": "read"}}, (self.inbox,), "issues: read"),
            ({"permissions": {"issues": "write", "metadata": "read", "contents": "read"}}, (self.inbox,), "contents: read"),
            ({"suspended_at": "2030-01-01T00:00:00Z"}, (self.inbox,), "When only this installation uses the App: open .* Unsuspend.*or nobody is sure, change nothing there. Make an App"),
        ):
            with self.subTest(says=says):
                self.world.installations.clear()
                self.world.install(self.app, repositories=repositories, **more)
                self.person(says)
        self.world.installations.clear()
        self.world.install(self.app, "example-org", (self.inbox,))
        self.person("click Install, choose alice")

    def test_all_repositories_of_an_account_with_one(self):
        self.world.install(self.app, repository_selection="all")
        self.person("can use every repository of alice")

    def test_app_that_works_for_others_too(self):
        """It is left as it is, and this installation gets an App of its own, in the browser or by hand."""
        others = [self.world.add_repository(f"alice/r{number}") for number in range(7)]
        self.world.install(self.app, repositories=(self.inbox, *others), permissions={"issues": "write", "metadata": "read", "contents": "write"})
        report = self.report("installation")
        self.assertEqual(len(report["person"]), 1, "nothing about its permissions")
        self.assertIn("alice/r0, alice/r1, alice/r2, alice/r3, alice/r4 and 2 more.", report["person"][0])
        before, old = copy.deepcopy(self.world.installations), dict(self.world.keychain)
        kept = self.base.with_name("start-others")
        state = self.keep(kept)
        for way in ("browser", "manual"):
            with self.subTest(way):
                self.restore(kept, state)
                self.assertIn("nhctl setup plan settings --set github_app.keychain.service=<new name>", report["person"][0])
                self.assertIn("nhctl setup app --again --name <name of the new App>", report["person"][0])
                self.done("settings", "--set", "github_app.keychain.service=own-key")
                self.assertIn("nhctl setup app --again --name", self.report("app")["person"][0])
                if way == "browser":
                    code, out, err = self.nhctl("setup", "app", "--again", "--name", "alice-inbox")
                else:
                    made = self.world.add_app("alice-inbox")
                    self.file.write_bytes(self.world.app_key(made))
                    self.refuses("import-key", self.file, "--app-id", made["id"], says="nhctl setup app --again --manual")
                    self.assertEqual(self.nhctl("setup", "app", "--again", "--manual", "--name", "alice-inbox")[0], 0)
                    self.assertIn("First look whether the App alice-inbox", self.report("app")["person"][0])
                    code, out, err = self.nhctl("setup", "import-key", self.file, "--app-id", made["id"])
                self.assertEqual(code, 0, out + err)
                self.finish()
                new = next(item for item in self.world.apps.values() if item["slug"] == "alice-inbox")
                self.world.install(new, repositories=(self.world.repository(),))
                self.done("installation")
                self.assertEqual(self.values(), (str(new["id"]), "alice-inbox"))
                self.assertEqual(self.world.installations[:-1], before)
                self.assertLessEqual(old.items(), self.world.keychain.items())
                self.refuses("import-key", self.file if way == "manual" else self.world.home / "x.pem", "--app-id", 1, says="not 1|is not there")

    def test_number_of_repositories_that_does_not_fit(self):
        """Only one repository in the list and in the count is enough."""
        self.world.install(self.app, repositories=(self.inbox,))
        real = self.world._as_app
        for count in (None, 0, 2):
            with self.subTest(count=count):
                def answer(method, path, authorization, count=count):
                    status, data = real(method, path, authorization)
                    return status, {**data, "total_count": count} if path.startswith("/installation/repositories") else data

                self.world._as_app = answer
                self.person(f"names 1 repositories that the App can use, but counts {count}, .*or nobody is sure, change nothing there")

    def test_app_that_has_written_already(self):
        """Its records count only as long as it is the App of the settings, so nobody is sent to another one."""
        other = self.world.add_repository("alice/diary")
        self.world.install(self.app, repositories=(self.inbox, other))
        for state in ("open", "closed"):  # an answered question is closed, and its record counts too
            with self.subTest(state):
                self.world.issues[1] = mock.Mock(state=state)
                text = self.report("installation")["person"][0]
                self.assertIn("do not take them away from it. alice/inbox has issues already.", text)
                self.assertIn("Leave the App, its repositories and the settings as they are", text)
                self.assertIn("Only when alice-needs-human[bot] has written no issue and no comment there: make an App", text)
        self.world.issues.clear()
        self.assertNotIn("has issues already", self.report("installation")["person"][0])

    def test_two_installations(self):
        for _ in range(2):
            self.world.install(self.app, repositories=(self.inbox,))
        self.assertRegex(self.report("installation")["facts"][0], "installed more than once on alice")

    def test_commands_that_do_not_work_yet(self):
        self.world.install(self.app, repositories=(self.inbox,))
        self.done("installation")
        os.rmdir(self.project_folder)
        self.assertRegex(self.report("installation")["facts"][0], "is missing or has no agent")

    def test_new_installation(self):
        first = self.world.install(self.app, repositories=(self.inbox,))
        self.done("installation")
        self.world.installations.remove(first)
        second = self.world.install(self.app, repositories=(self.inbox,))
        self.done("installation")
        self.assertEqual(self.settings()["github_app"]["installation_id"], str(second["id"]))


class ServerTest(unittest.TestCase):
    def test_closed_server_takes_nothing(self):
        with LocalServer("https://github.com/settings/apps/new", "alice/<b>", lambda address: {"redirect_url": address}) as server:
            self.assertEqual(server.answer([server.host], urllib.parse.urlsplit(server.url).path)[0], 200)
            self.assertIn("alice/&lt;b&gt;", server.answer([server.host], urllib.parse.urlsplit(server.url).path)[1])
            self.assertIsNone(server.wait(0.01))
            late = f"{urllib.parse.urlsplit(server.url).path}created?code=abc&state={server._state}"
            self.assertEqual(server.answer([server.host], late)[0], 410)
            self.assertNotIn(server._state, repr(server))


class OtherInstanceTest(AppCase):
    def test_commands_name_the_instance(self):
        """Without --instance, a copied command would work on the instance of the pointer file."""
        folder = self.world.folder
        (self.world.home / ".config" / "needs-human" / "instance").write_text("/somewhere/else\n", encoding="utf-8")
        code, out, err = self.nhctl("--instance", folder, "setup", "plan", "app")
        self.assertIn(f"nhctl --instance {folder} setup app (makes the App", out)
        code, out, err = self.nhctl("--instance", folder, "setup", "status", "app", "--json")
        self.assertIn(f"nhctl --instance {folder} setup app", out)
        self.world.browser = lambda url: None
        with mock.patch.object(app, "WAIT", 0.1):
            code, out, err = self.nhctl("--instance", folder, "setup", "app")
        self.assertIn(f"nhctl --instance {folder} setup app --again", err)
        self.assertNotIn("nhctl setup ", out + err)


if __name__ == "__main__":
    unittest.main()
