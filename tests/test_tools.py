"""The local check tools (tools/): private information, links in documents, the choice of Pythons for the tests, the pre-push hook.

All names of people and private words are made up. Examples that a structural rule of the checker would find are written in
parts, so that this file passes. The git settings of the temporary repositories name AUTHOR: any other author is a finding.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unicodedata
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - prepares the settings for the tests before nhctl is imported
from tests.helpers import without_env

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "tools" / "hooks" / "pre-push"

WORDS = """
# made-up words
\\bacmecorp\\b
\\bjunho\\b
allow: github\\.com/junho/tool
name: Junho Vale
name: Zoë Ångvik
name: Kai Rowan
"""
AUTHOR = {"name": "maker", "email": "1+maker@users.noreply.github.com"}


def load(name: str, path: Path):
    """Load a file of tools/ as a module, also an executable without a file extension."""
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    sys.modules[name] = module
    loader.exec_module(module)
    return module


check_private = load("check_private", ROOT / "tools" / "check_private.py")
check_links = load("check_links", ROOT / "tools" / "check_links.py")
check_manuals = load("check_manuals", ROOT / "tools" / "check_manuals.py")
check = load("needs_human_check", ROOT / "tools" / "check")
own_folders = check.own_folders


class GitCase(unittest.TestCase):
    """A temporary repository with a remote."""

    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.work)
        self.env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
        self.remote, self.repo = self.work / "remote.git", self.work / "repo"
        self.git("init", "-q", "--bare", str(self.remote), cwd=self.work)
        self.git("init", "-q", "-b", "main", str(self.repo), cwd=self.work)
        self.git("remote", "add", "origin", str(self.remote))
        for key, value in AUTHOR.items():
            self.git("config", f"user.{key}", value)
        self.words = self.work / "words.txt"
        self.words.write_text(WORDS, encoding="utf-8")

    def git(self, *args, cwd=None, author=AUTHOR, check=True, text=None, **env):
        who = {f"GIT_{role}_{key.upper()}": value for role in ("AUTHOR", "COMMITTER") for key, value in author.items()}
        command = ["git", *args]
        return subprocess.run(command, cwd=cwd or self.repo, env={**self.env, **who, **env}, check=check, capture_output=True, text=True, input=text)

    def store(self, kind: str, text: str) -> str:
        """Store a commit or tag as it is written here, also one that git commands would not make."""
        return self.git("hash-object", "-t", kind, "-w", "--stdin", "--literally", text=text).stdout.strip()

    def commit(self, files, message="Change", author=AUTHOR) -> str:
        for name, text in files.items():
            path = self.repo / name
            if text is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(text if isinstance(text, bytes) else text.encode())
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message, author=author)
        return self.git("rev-parse", "HEAD").stdout.strip()


# Korean words for the rule about Korean text. Not written as \u codes, because the rule finds those here too.
KOREAN, KOREAN_TEST = ("".join(map(chr, codes)) for codes in ((0xD55C, 0xAE00), (0xD14C, 0xC2A4, 0xD2B8)))


def html_codes(text: str) -> str:
    return "".join(f"&#{ord(letter)};" for letter in text)


class WordsTest(unittest.TestCase):
    def found(self, text: str) -> list:
        checker = check_private.Checker(check_private.Words(WORDS))
        return [str(item) for item in checker.text("a.md", text)]

    def test_word_and_line(self):
        self.assertEqual(self.found("one\nAcmeCorp here"), ["a.md:2: private word (line 3 of the list)"])
        self.assertEqual(self.found("acmecorporation"), [])

    def test_allowed_text(self):
        self.assertEqual([item for item in self.found("see github.com/" + "junho/tool") if "private" in item], [])
        self.assertIn("line 4", self.found("written by junho")[0])

    def test_names_in_any_form(self):
        for text in ("Junho Vale", "VALE, JUNHO", "junho.vale", "JunhoVale", "vale_junho", "junho\nvale", "ZoëÅngvik", "Zoë Ångvik", "Z o ë Å n g v i k",
                     *(f"Junho{mark}Vale" for mark in ("/", "+", "\u2013", "|", "_/_", "%20", "&", ":", "\n\n- ")), "docs/junho/vale.md", "Jun-ho Vale", "Zoë%2FÅngvik"):
            with self.subTest(text):
                self.assertTrue([item for item in self.found(text) if "line 6" in item or "line 7" in item], self.found(text))
        for text in ("Junho and Vale", "Junho 1 Vale", "Zoë and Ångvik"):
            with self.subTest(text):
                self.assertEqual([item for item in self.found(text) if "line 6" in item or "line 7" in item], [])

    def test_every_way_to_write_a_word(self):
        """Letters with separate accents, full-width letters, invisible characters. For words with a Korean particle see tests/korean/."""
        decomposed = unicodedata.normalize("NFD", "ZoëÅngvik")
        self.assertNotEqual(decomposed, "ZoëÅngvik")
        for text, line in ((decomposed, 7), ("Zo\u200bë Ångvik", 7), ("Ｊｕｎｈｏ Ｖａｌｅ", 6), ("J u n h o V a l e", 6), ("Jun\u00adho Vale", 6),
                           ("ＡｃｍｅＣｏｒｐ", 3), ("acme\u2060corp", 3)):
            with self.subTest(text):
                self.assertIn(f"a.md:1: private word (line {line} of the list)", self.found(text))

    def test_hidden_characters_inside_a_name(self):
        """Invisible characters count as absent, whatever their kind and place, also between a letter and its accent."""
        for code in (0x200B, 0x2060, 0xAD, 0xFE0F, 0xE0101, 0x34F, 0x3164, 0xFFA0, 0x115F, 0x180B, 0x1, 0x7F):
            for text, line in (("ZoëÅngvik", 7), (unicodedata.normalize("NFD", "ZoëÅngvik"), 7), ("Junho Vale", 6), ("AcmeCorp", 3)):
                hidden = chr(code).join(text)
                with self.subTest(code=hex(code), text=ascii(text)):
                    self.assertIn(f"a.md:1: private word (line {line} of the list)", self.found(hidden))

    def test_characters_written_as_codes(self):
        """A character written as a code in a URL, in HTML or in a string counts as that character. Line numbers stay the same."""
        name, decomposed = "Zoë Ångvik", unicodedata.normalize("NFD", "Zoë Ångvik")
        for text, line in ((urllib.parse.quote(name), 7), (urllib.parse.quote(decomposed), 7), (urllib.parse.quote(name).lower(), 7), (json.dumps(name), 7),
                           (json.dumps(decomposed), 7), (html_codes(name), 7), (html_codes(decomposed), 7), ("Zoe&#776; A&#778;ngvik", 7), ("Junho&nbsp;Vale", 6), ("Junho\\nVale", 6), ("Junho\\fVale", 6), ("Junho\\bVale", 6), ("Junho\\x00\\vVale", 6),
                           ("Junho\\u2013Vale", 6), ("Junho%0AVale", 6), ("%4Aunho Vale", 6), ("%41cmeCorp", 3), ("Acme\\u0043orp", 3),
                           ("\\U0000004Aunho Vale", 6), ("\\U0000004a\\u0075nho Vale", 6), ("\\x4aunho Vale", 6), ("\\u{4a}unho Vale", 6), ("Zo\\xc3\\xab \\xc5ngvik", 7),
                           ("\\112unho Vale", 6), ("Zo\\303\\253 \\305ngvik", 7), ("&#74unho Vale", 6), ("&#x4Aunho Vale", 6), ("Zo&euml &Aringngvik", 7), ("\\N{LATIN CAPITAL LETTER J}unho Vale", 6)):
            with self.subTest(text):
                self.assertIn(f"a.md:2: private word (line {line} of the list)", self.found(f"%0A\n{text}\nend"))
                checker = check_private.Checker(check_private.Words(WORDS))
                self.assertEqual(checker.masked(f"docs/{text}/a.md").replace("***", "").replace(" ", ""), "docs//a.md")
        for text in ("100%", "%zz", "&unknown;", "\\ud800", "%ff%fe", "\\u12", "a & b;", "\\Uffffffff", "\\U0001f600", "\\ud83d\\ude00", "\\xff", "\\1", "\\777", "\\N{NO SUCH NAME}", "\\N{}", "&#x110000", "a&b=c"):
            with self.subTest(text):
                self.assertEqual(self.found(text), [])

    def test_the_list_in_another_form(self):
        words = check_private.Words("\ufeff" + unicodedata.normalize("NFD", "crème\nname: Zoë Ångvik"))
        self.assertEqual([number for _start, _end, number in words.search("crème ÅngvikZoë")], [1, 2])

    def test_names_have_no_exception(self):
        """The list of allowed texts does not apply to names of people."""
        words = check_private.Words("name: Junho Vale\nallow: Junho Vale")
        self.assertEqual([number for _start, _end, number in words.search("by Junho Vale")], [1])

    def test_nothing_private_is_printed(self):
        checker = check_private.Checker(check_private.Words(WORDS))
        home = "/Users/" + "somebody/x"
        for text in ("AcmeCorp", home, "junho@" + "mail.co.kr", "https://github.com/" + "somebody/secret"):
            with self.subTest(text):
                found = checker.text(f"docs/{text}/a.md", text) + checker.name("file", f"docs/{text}/a.md")
                self.assertTrue(found)
                for item in found:
                    self.assertRegex(str(item), r"^(?:file name )?docs/[/*a-zA-Z.:]*/a\.md:1: ")
                    for part in ("acme", "somebody", "junho", "mail.co", "secret"):
                        self.assertNotIn(part, str(item).lower())

    def test_unusable_lists(self):
        for text, reason in (("(", "line 1"), ("name:", "line 1"), ("# nothing\n", "empty")):
            with self.subTest(text), tempfile.TemporaryDirectory() as folder:
                path = Path(folder, "words.txt")
                path.write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(check_private.CheckError, reason):
                    check_private.load_checker(path)

    def test_missing_list(self):
        with self.assertRaisesRegex(check_private.CheckError, "no private word list"):
            check_private.load_checker(None, require_words=True)
        with self.assertRaisesRegex(check_private.CheckError, "there is no word list"):
            check_private.find_words(Path("/nonexistent/words.txt"))

    def test_where_the_list_is_found(self):
        with tempfile.TemporaryDirectory() as folder:
            home, instance = Path(folder, "home"), Path(folder, "instance")
            (home / ".config" / "needs-human").mkdir(parents=True)
            (home / ".config" / "needs-human" / "instance").write_text(f"{instance}\n", encoding="utf-8")
            pointer = home / ".config" / "needs-human" / "instance"
            with without_env("NHCTL_INSTANCE_DIR", "CHECK_PRIVATE_WORDS"), mock.patch.dict(os.environ, HOME=str(home)):
                self.assertIsNone(check_private.find_words(None))
                (instance / "config").mkdir(parents=True)
                words = instance / "config" / "instance-words.txt"
                words.write_text("x\n", encoding="utf-8")
                self.assertEqual(check_private.find_words(None), words)
                # An empty or relative setting, a variable that is no longer used and a wrong path do not count as "no list".
                for name, value in (("CHECK_PRIVATE_WORDS", str(Path(folder, "other.txt"))), ("CHECK_PRIVATE_WORDS", ""), ("CHECK_PRIVATE_WORDS", "words.txt"),
                                    ("NHCTL_INSTANCE_DIR", ""), ("NHCTL_INSTANCE_DIR", "instance"), ("CPCTL_INSTANCE_DIR", str(instance)), ("CPCTL_INSTANCE", "")):
                    with self.subTest(name=name, value=value), mock.patch.dict(os.environ, {name: value}), self.assertRaises(check_private.CheckError):
                        check_private.find_words(None)
                for text in ("", "instance\n", f"{instance}\n{instance}\n"):
                    pointer.write_text(text, encoding="utf-8")
                    with self.subTest(pointer=text), self.assertRaises(check_private.CheckError):
                        check_private.find_words(None)
                pointer.unlink()
                self.assertIsNone(check_private.find_words(None))


class StructureTest(unittest.TestCase):
    def rules(self, text: str) -> list:
        checker = check_private.Checker(check_private.Words())
        return [item.rule for item in checker.text("a.md", text)]

    def test_refused(self):
        cases = {
            "home path": "/Users/" + "junho/work",
            "e-mail address": "junho@" + "mail.co.kr",
            "UUID": "0f8fad5b-d9cb-469f" + "-a165-70867728950e",
            "Orca handle": "orca_session_id:" + "0f8fad5b-d9cb",
            "issue-tracker key": "see ABC" + "-123.",
            "credential": "ghp_" + "a1b2c3d4e5f6g7h8i9",
            "AI attribution": "Co-Authored-By: " + "Claude <x@example.com>",
            "GitHub repository that is not on the allow list": "https://github.com/" + "junho/secret",
        }
        for rule, text in cases.items():
            with self.subTest(rule):
                self.assertIn(rule, self.rules(text))

    def test_refused_in_other_forms(self):
        key, host = "SHOP" + "-123", "github" + ".com/"
        cases = {
            "home path": ("/Users/" + "zoë/work", "C:\\Users\\" + "junho\\x", "c:\\\\users\\\\" + "junho", "file:///home/" + "junho.vale",
                          "/users/" + "junho/work", "/USERS/" + "junho", "file:///users/" + "junho"),
            "issue-tracker key": (f"feature/{key}-fix", f"refs/heads/{key}-fix", f"fix-{key}", f"fix_{key}_login"),
            "GitHub repository that is not on the allow list": (
                "GitHub.com/" + "junho/secret", f"in {host}" + "junho/secret",
                "https://raw.githubusercontent.com/" + "junho/secret/main/a", "https://codeload.github.com/" + "junho/secret/zip/main"),
        }
        for rule, texts in cases.items():
            for text in texts:
                with self.subTest(text):
                    self.assertIn(rule, self.rules(text))

    def test_refused_when_written_as_codes(self):
        cases = {
            "home path": "/Users/" + "junho/work",
            "e-mail address": "junho@" + "mail.co.kr",
            "UUID": "0f8fad5b-d9cb-469f" + "-a165-70867728950e",
            "issue-tracker key": "ABC" + "-123",
            "GitHub repository that is not on the allow list": "github" + ".com/junho/secret",
        }
        checker = check_private.Checker(check_private.Words())
        for rule, text in cases.items():
            for coded in (html_codes(text), "".join(f"%{ord(letter):02X}" for letter in text), re.sub(r"\W", lambda match: f"%{ord(match.group(0)):02x}", text)):
                with self.subTest(coded):
                    self.assertEqual([str(item) for item in checker.text("a.md", f"%0A\n{coded}\nend")], [f"a.md:2: {rule}"])
                    self.assertEqual(checker.masked(f"docs/{coded}/a.md"), "docs/***/a.md")

    def test_korean_text_only_in_its_files(self):
        word = KOREAN
        checker = check_private.Checker(check_private.Words())
        for text in (word, f"fine\n{word}", unicodedata.normalize("NFD", word), "\u3131", "\uffa1"):
            with self.subTest(ascii(text)):
                self.assertEqual([str(item) for item in checker.text("a.md", text)], [f"a.md:{text.count(chr(10)) + 1}: {check_private.KOREAN_RULE}"])
                self.assertEqual(checker.text("a.md", text, korean=True), [])
        self.assertEqual(self.rules("ελληνικά 日本語 français"), [])
        self.assertEqual(checker.name("file", f"docs/{word}.md")[0].rule, check_private.KOREAN_RULE)
        self.assertEqual([item.rule for item in checker.identity("author", f"{word} <1+a@users.noreply.github.com>", {})], ["not an identity in the git settings of this computer"])
        for name, allowed in (("README.ko.md", True), ("docs/manual/ko/setup.md", True), ("tests/korean/test_a.py", True), ("README.ko.md.txt", False),
                              ("x/README.ko.md", False), ("nhctl/text/en.py", False), ("tests/korean.py", False), ("README.md", False), ("docs/design.md", False),
                              ("docs/manual/en/setup.md", False)):
            with self.subTest(name):
                self.assertEqual(check_private.may_be_korean(name), allowed)

    def test_korean_text_written_as_codes(self):
        word = KOREAN_TEST
        checker = check_private.Checker(check_private.Words())
        for text in (urllib.parse.quote(word), html_codes(word), json.dumps(word), json.dumps(" ".join(word)), json.dumps(" ".join(unicodedata.normalize("NFD", word[0]))), "".join(f"\\U{ord(letter):08x}" for letter in word),
                     "".join(f"\\x{byte:02x}" for byte in word.encode()), json.dumps(unicodedata.normalize("NFD", word)), json.dumps(word[0]), f"[{html_codes(word[0])}-z] {word[1]}",
                     html_codes(word).replace(";", ""), "".join(f"\\{byte:o}" for byte in word.encode()),
                     "".join(f"\\x{byte:02x}" if place % 3 else f"\\{byte:o}" for place, byte in enumerate(word.encode())), "".join(f"\\x{byte:02x}" for byte in word.encode()) + "\\x00",
                     "\\xff\\0" + "".join(f"\\x{byte:02x}" for byte in word.encode()) + "\\351", "".join(f"\\N{{{unicodedata.name(letter)}}}" for letter in word),
                     urllib.parse.quote("-".join(word)), html_codes("-".join(word)), json.dumps("-".join(word)), "[" + json.dumps(f"{word[0]}-{word[1]}") + "]"):
            with self.subTest(text):
                self.assertIn(f"a.md:2: {check_private.KOREAN_RULE}", [str(item) for item in checker.text("a.md", f"%0A\n{text}\nend")])
                self.assertEqual(checker.text("a.md", text, korean=True), [])
        self.assertEqual(checker.name("tag", urllib.parse.quote("-".join(word)))[0].rule, check_private.KOREAN_RULE)
        # A range of a regular expression that covers a whole block, and a single part of a syllable, are no text.
        for text in ("[\\u1100-\\u11ff\\u3130-\\u318f\\uac00-\\ud7a3]", '"\\u11ff"', "\\uac00-\\ud7a3", "\\\\uac00-\\\\ud7a3", "[\\u3131-\\u314e]|[\\u314f-\\u3163]", "%E3%81%82"):
            with self.subTest(text):
                self.assertEqual(self.rules(text), [])

    def test_allowed(self):
        for text in ("/Users/alice/work", "a@example.com", "git@github.com:example-org/app.git", "UTF-8 SHA-256", "https://docs.github.com/en/rest/issues",
                     "https://github.com/users/alice/projects/1", "00000000-0000-0000-0000-000000000000", "1+a@users.noreply.github.com",
                     "/Users/<name>/work", "/Users/$USER", "/Users/*/x", "/Users/.../x", "[A-Z0-9]"):
            with self.subTest(text):
                self.assertEqual(self.rules(text), [])


class CommitsTest(GitCase):
    def check(self, *args) -> tuple:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check_private.main(["--repository", str(self.repo), "--words", str(self.words), *args])
        return code, out.getvalue() + err.getvalue()

    def test_files(self):
        self.commit({"a.md": "fine\n", ".gitignore": "tmp/\n"})
        (self.repo / "tmp").mkdir()
        (self.repo / "tmp" / "notes.md").write_text("AcmeCorp", encoding="utf-8")
        self.assertEqual(self.check()[0], 0)
        (self.repo / "new.md").write_text("AcmeCorp", encoding="utf-8")
        code, output = self.check()
        self.assertEqual(code, 1)
        self.assertIn("new.md:1: private word", output)

    def test_korean_text_in_files_and_commits(self):
        word, rule = KOREAN, check_private.KOREAN_RULE
        self.commit({"docs/manual/ko/setup.md": f"{word}\n", "a.md": f"fine\n{word}\n"}, message=f"Add {word}")
        for args in ((), ("--commits", "HEAD")):
            with self.subTest(args):
                code, output = self.check(*args)
                self.assertEqual(code, 1)
                self.assertIn(f"a.md:2: {rule}", output)
                self.assertNotIn(f"setup.md:1: {rule}", output)
                self.assertEqual(f"message:1: {rule}" in output, bool(args))

    def test_removed_text_is_found_in_the_earlier_commit(self):
        self.commit({"a.md": "AcmeCorp\n"})
        last = self.commit({"a.md": "fine\n"})
        self.assertEqual(self.check()[0], 0)
        self.assertEqual(self.check("--commits", "HEAD~1..HEAD")[0], 0)
        code, output = self.check("--commits", last)
        self.assertEqual(code, 1)
        self.assertIn("a.md:1: private word", output)

    def test_removed_file_name_is_found(self):
        self.commit({"acmecorp.md": "fine\n"})
        self.commit({"acmecorp.md": None, "b.md": "fine\n"})
        code, output = self.check("--commits", "HEAD")
        self.assertEqual(code, 1)
        self.assertIn("file name ***:1: private word", output)
        self.assertNotIn("acmecorp", output.lower())

    def test_content_that_is_not_text(self):
        """Content that cannot be read does not count as passed. It is found in the earlier commit also after it was removed."""
        for name, data in (("a.bin", b"\x89PNG\xff\xfe"), ("b.txt", "AcmeCorp".encode("utf-16")), ("c.txt", b"Acme\0Corp")):
            with self.subTest(name):
                (self.repo / name).write_bytes(data)
                self.assertIn(f"{name}:1: content that is not UTF-8 text", self.check()[1])
                self.commit({name: data})
                self.commit({name: None, f"{name}.md": "fine\n"})
                self.assertEqual(self.check()[0], 0)
                self.assertIn(f"{name}:1: content that is not UTF-8 text", self.check("--commits", "HEAD~1")[1])

    def test_pictures_that_were_looked_at(self):
        """Only the exact content at its own place passes, in the files and in a commit."""
        pictures = {name: (ROOT / name).read_bytes() for name in check_private.LOOKED_AT}
        self.assertEqual({name: hashlib.sha256(data).hexdigest() for name, data in pictures.items()}, check_private.LOOKED_AT)
        self.commit(pictures)
        self.assertEqual([self.check()[0], self.check("--commits", "HEAD -1")[0]], [0, 0])
        for name, data in pictures.items():
            others = [other for place, other in pictures.items() if place != name]
            for place, wrong in [(name, data + b"\0"), (name, data[:-1]), ("copy.png", data), (f"docs/{name}", data), *((name, other) for other in others)]:
                with self.subTest(name=name, place=place, size=len(wrong)):
                    self.commit({place: wrong})
                    for args in ((), ("--commits", "HEAD -1")):
                        self.assertIn(f"{place}:1: content that is not UTF-8 text", self.check(*args)[1])
                    self.commit({name: data, **({} if place == name else {place: None})})
                    self.assertEqual(self.check()[0], 0)
            self.assertIn("text:1: content that is not UTF-8 text", self.check("--text", str(self.repo / name))[1])

    def test_symbolic_link(self):
        (self.repo / "link").symlink_to("AcmeCorp")
        self.assertIn("link:1: private word", self.check()[1])
        self.commit({})
        self.assertIn("link:1: private word", self.check("--commits", "HEAD")[1])

    def test_submodule(self):
        first = self.commit({"a.md": "fine\n"})
        self.git("update-index", "--add", "--cacheinfo", f"160000,{first},vendor/acmecorp")
        self.git("commit", "-q", "-m", "Add")
        (self.repo / "vendor" / "acmecorp").mkdir(parents=True)
        for args in ((), ("--commits", "HEAD")):
            with self.subTest(args):
                code, output = self.check(*args)
                self.assertEqual(code, 1)
                self.assertIn("vendor/***:1: a submodule or another repository cannot be checked", output)
                self.assertIn("file name vendor/***:1: private word", output)

    def test_message_and_people(self):
        for message, author, expected in (
            ("For AcmeCorp", AUTHOR, "message:1: private word"),
            ("Change", {"name": "Junho Vale", "email": AUTHOR["email"]}, "author:1: private word"),
            ("Change", {"name": "a", "email": "a@example.com"}, "committer:1: e-mail address"),
        ):
            with self.subTest(expected):
                self.commit({"a.md": message + str(author)}, message, author)
                code, output = self.check("--commits", "HEAD~1..HEAD" if expected[0] != "m" else "HEAD")
                self.assertEqual(code, 1)
                self.assertIn(expected, output)

    def test_only_the_identities_of_this_computer(self):
        """The noreply address of another person is a finding too: it may be an identity that got in by mistake."""
        other = {"name": "helper", "email": "2+helper@users.noreply.github.com"}
        self.commit({"a.md": "fine\n"}, author=other)
        self.git("tag", "-a", "v1", "-m", "fine", author=other)
        for args, place in ((("--commits", "HEAD"), "author"), (("--ref", "refs/tags/v1"), "tagger")):
            with self.subTest(place):
                code, output = self.check(*args)
                self.assertEqual(code, 1)
                self.assertIn(f"{place}:1: not an identity in the git settings of this computer", output)
                self.assertNotIn("helper", output)
                self.assertEqual(self.check(*args, "--any-author")[0], 0)
        self.git("config", "--add", "needs-human.identity", f"{other['name']} <{other['email']}>")
        self.assertEqual(self.check("--commits", "HEAD", "--ref", "refs/tags/v1")[0], 0)

    def test_another_address_only_for_a_listed_identity(self):
        """An address that is not a noreply address becomes public with the commit. The usual setting of git does not say that this is
        wanted, and an entry for one identity says nothing about another one."""
        address = "helper@" + "mail.no-such-host.dev"
        rule = "e-mail address that is not a GitHub noreply address"
        author = {"name": "helper", "email": address}
        self.commit({"a.md": "fine\n"}, author=author)
        self.git("tag", "-a", "v1", "-m", "fine", author=author)
        checks = ("--commits", "HEAD", "--ref", "refs/tags/v1")
        places = ("author", "committer", "tagger")
        for name, value in author.items():
            self.git("config", f"user.{name}", value)
        for listed in ("", f"other <{address}>", f"helper <x{address}>", address, f"x\nhelper <{address}>", f"helper <{address}>\n"):
            with self.subTest(listed=listed):
                if listed:
                    self.git("config", "--add", "needs-human.identity", listed)
                code, output = self.check(*checks)
                self.assertEqual((code, [output.count(f"{place}:1: {rule}") for place in places]), (1, [1, 1, 1]), output)
                self.assertNotIn(address, output)
        self.git("config", "--add", "needs-human.identity", f"helper <{address}>")
        code, output = self.check(*checks)
        self.assertEqual(code, 0, output)

    def test_a_listed_address_stays_a_finding_everywhere_else(self):
        """Also when a text is nothing but the identity, as in the line of the word list that allows it, and however its characters are written."""
        author = {"name": "helper", "email": "helper@" + "acmecorp.dev"}
        identity = f"{author['name']} <{author['email']}>"
        self.words.write_text(f"{WORDS}allow: ^{re.escape(identity)}$\n", encoding="utf-8")
        self.git("config", "--add", "needs-human.identity", identity)
        self.commit({"a.md": "fine\n"}, author=author)
        self.assertEqual(self.check("--commits", "HEAD"), (0, "check_private: 0 finding(s) (structural rules and private words)\n"))
        for form in (str, html_codes, urllib.parse.quote, lambda text: "".join(f"\\u{ord(letter):04x}" for letter in text)):
            text = form(identity)
            for files, message, place in (({"a.md": text}, "fine", "a.md"), ({f"{text}.md": "fine\n"}, "fine", "file name"), ({"a.md": f"fine {text[:3]}\n"}, text, "message")):
                with self.subTest(text=text, place=place):
                    self.commit(files, message, author)
                    code, output = self.check("--commits", "HEAD^!")
                    self.assertEqual(code, 1, output)
                    self.assertRegex(output, rf"(?m)^.*{place}.*:1: {check_private.EMAIL_RULE}$")
                    for private in (author["email"], form(author["email"])):
                        self.assertNotIn(private, output)
            self.assertIn(f"ref name refs/heads/***:1: {check_private.EMAIL_RULE}", self.check("--ref", f"refs/heads/{form(author['email'])}")[1])

    def test_a_listed_identity_is_checked_for_private_words(self):
        """The word list has to allow it too, and it cannot allow the name of a person."""
        for number, (name, domain, last) in enumerate((("maker", "acmecorp.dev", 0), ("Junho Vale", "no-such-host.dev", 1))):
            identity = f"{name} <maker@{domain}>"
            self.commit({"a.md": f"{number}\n"}, author={"name": name, "email": f"maker@{domain}"})
            self.git("config", "--add", "needs-human.identity", identity)
            for text, expected in ((WORDS, 1), (f"{WORDS}allow: ^{re.escape(identity)}$\n", last)):
                with self.subTest(name=name, expected=expected):
                    self.words.write_text(text, encoding="utf-8")
                    code, output = self.check("--commits", "HEAD^!" if number else "HEAD")
                    self.assertEqual((code, "author:1: private word" in output), (expected, bool(expected)), output)

    def test_any_author_still_checks_words_and_rules(self):
        self.commit({"a.md": "fine\n"}, author={"name": "x /Users/" + "junho", "email": "acmecorp@example.com"})
        code, output = self.check("--commits", "HEAD", "--any-author")
        self.assertEqual(code, 1)
        self.assertIn("author:1: home path", output)
        self.assertIn("author:1: private word (line 3 of the list)", output)

    def test_headers_of_a_commit(self):
        """Headers that git show does not display are checked in the raw text."""
        commit = self.commit({"a.md": "fine\n"})
        text = self.git("cat-file", "commit", commit).stdout
        signed = text.replace("\n\n", "\ngpgsig -----BEGIN PGP SIGNATURE-----\n Comment: AcmeCorp\n -----END PGP SIGNATURE-----\n\n", 1)
        self.assertIn("signature:2: private word", self.check("--commits", self.store("commit", signed))[1])
        for header in ("encoding EUC-KR", "note AcmeCorp", "author " + "junho <1+maker@users.noreply.github.com> 1 +0000"):
            with self.subTest(header):
                code, output = self.check("--commits", self.store("commit", text.replace("\n\n", f"\n{header}\n\n", 1)))
                self.assertEqual(code, 2)
                self.assertIn("a header that this check does not know, or one twice", output)

    def test_replaced_commit(self):
        """The commit that would be pushed is checked, not the one that git replace shows in its place."""
        bad = self.commit({"a.md": "AcmeCorp\n"})
        good = self.git("commit-tree", "-m", "fine", self.git("mktree", text="").stdout.strip()).stdout.strip()
        self.git("replace", "-f", bad, good)
        self.assertEqual(self.check("--commits", bad)[0], 1)

    def test_a_folder_inside_a_repository(self):
        """The repository of a folder further up is neither checked nor recorded instead."""
        self.commit({"sub/a.md": "fine\n"})
        code, output = self.check("--repository", str(self.repo / "sub"))
        self.assertEqual(code, 2)
        self.assertIn("is not the top folder of a git repository", output)

    def test_annotated_tag(self):
        self.commit({"a.md": "fine\n"})
        self.git("tag", "-a", "v1", "-m", "For AcmeCorp")
        code, output = self.check("--ref", "refs/tags/v1")
        self.assertEqual(code, 1)
        self.assertIn("tag message:1: private word", output)

    def test_tag_of_a_tag(self):
        self.commit({"a.md": "fine\n"})
        self.git("tag", "-a", "acmecorp", "-m", "For AcmeCorp")
        self.git("tag", "-a", "v1", "-m", "fine", "acmecorp")
        code, output = self.check("--ref", "refs/tags/v1")
        self.assertEqual(code, 1)
        self.assertIn("tag name ***:1: private word", output)
        self.assertIn("tag message:1: private word", output)

    def test_headers_of_a_tag(self):
        self.commit({"a.md": "fine\n"})
        self.git("tag", "-a", "v1", "-m", "fine")
        text = self.git("cat-file", "tag", "v1").stdout.replace("\n\n", "\nnote AcmeCorp\n\n", 1)
        self.git("update-ref", "refs/tags/v2", self.store("tag", text))
        self.assertEqual(self.check("--ref", "refs/tags/v2")[0], 2)

    def test_text_to_publish(self):
        body = self.work / "body.md"
        body.write_text("Thanks, AcmeCorp", encoding="utf-8")
        self.assertEqual(self.check("--text", str(body))[0], 1)

    def test_check_that_cannot_run_is_not_a_pass(self):
        self.assertEqual(self.check("--commits", "no-such-commit")[0], 2)
        self.assertEqual(self.check("--words", "/nonexistent/words.txt")[0], 2)


class PrePushTest(GitCase):
    def setUp(self):
        super().setUp()
        # The hook of the temporary repository uses the checker of this one, as with the hook of another, reviewed checkout.
        self.git("config", "core.hooksPath", str(HOOK.parent))
        self.env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{self.env['PATH']}"

    def push(self, *refs, words=True):
        return self.git("push", "-q", "origin", *refs, check=False, **({"CHECK_PRIVATE_WORDS": str(self.words)} if words else {}))

    def record(self) -> None:
        repository = check_private.Repository(self.repo)
        check.record(repository, repository.tree("HEAD"))

    def remote_refs(self) -> str:
        return self.git("for-each-ref", "--format=%(refname)", cwd=self.remote).stdout

    def test_checked_tree_is_pushed(self):
        self.commit({"a.md": "fine\n"})
        self.record()
        result = self.push("main")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(self.remote_refs(), "refs/heads/main\n")

    def test_unchecked_tree_is_refused(self):
        self.commit({"a.md": "fine\n"})
        result = self.push("main")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("has not passed tools/check", result.stderr)
        self.assertEqual(self.remote_refs(), "")

    def test_private_word_in_an_earlier_commit_is_refused(self):
        self.commit({"a.md": "AcmeCorp\n"})
        self.commit({"a.md": "fine\n"})
        self.record()
        result = self.push("main")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("private word", result.stderr)

    def test_only_new_commits_are_checked(self):
        self.commit({"a.md": "AcmeCorp\n"})
        self.git("push", "-q", "--no-verify", "origin", "main")
        self.commit({"a.md": "fine\n"})
        self.record()
        self.assertEqual(self.push("main").returncode, 0)

    def test_new_branch_is_checked_in_full(self):
        """A commit that a remote-tracking ref names is not assumed to be on the remote: the remote may be gone or the ref old."""
        bad = self.commit({"a.md": "AcmeCorp\n"})
        self.git("update-ref", "refs/remotes/origin/main", bad)
        self.commit({"a.md": "fine\n"})
        self.record()
        result = self.push("main")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("a.md:1: private word", result.stderr)

    def test_new_branch_next_to_one_that_the_remote_reports(self):
        self.commit({"a.md": "AcmeCorp\n"})
        self.git("push", "-q", "--no-verify", "origin", "main")
        self.commit({"a.md": "fine\n"})
        self.record()
        result = self.push("main", "main:topic")
        self.assertEqual((result.returncode, result.stderr), (0, ""))

    def test_tag_without_a_commit(self):
        self.commit({"a.md": "fine\n"})
        self.record()
        self.git("tag", "v1", self.git("rev-parse", "HEAD^{tree}").stdout.strip())
        self.assertIn("does not point to a commit", self.push("v1").stderr)

    def test_branch_name_and_tag_message(self):
        self.commit({"a.md": "fine\n"})
        self.record()
        result = self.push("main:acmecorp-fix")
        self.assertIn("ref name refs/heads/***:1: private word", result.stderr)
        for mark in "/+|\u2013":
            with self.subTest(mark):
                result = self.push(f"main:fix/kai{mark}rowan")
                self.assertRegex(result.stderr, r"ref name refs/heads/fix/\*\*\*(/\*\*\*)?:1: private word")
        self.git("branch", "acmecorp")
        self.git("commit", "-q", "--allow-empty", "-m", "Change")
        self.commit({"b.md": "fine\n"})
        self.git("branch", "-f", "acmecorp")
        result = self.push("acmecorp:topic")
        self.assertIn("refs/heads/***: tree", result.stderr)
        self.assertNotIn("acmecorp", result.stderr.split("error: failed")[0])
        self.record()
        self.git("tag", "-a", "v1", "-m", "For AcmeCorp")
        # Pushed under another name, the tag itself is still checked.
        result = self.push("v1:refs/tags/v2")
        self.assertIn("tag message:1: private word", result.stderr)
        self.assertEqual(self.remote_refs(), "")

    def test_without_a_word_list_nothing_is_pushed(self):
        self.commit({"a.md": "fine\n"})
        self.record()
        result = self.push("main", words=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no private word list", result.stderr)

    def test_deleting_a_branch(self):
        self.commit({"a.md": "fine\n"})
        self.git("push", "-q", "--no-verify", "origin", "main", "main:old")
        self.assertEqual(self.push(":old").returncode, 0)
        self.assertEqual(self.remote_refs(), "refs/heads/main\n")

    def test_worktrees_share_the_record(self):
        self.commit({"a.md": "fine\n"})
        self.record()
        worktree = self.work / "wt"
        self.git("worktree", "add", "-q", "-b", "topic", str(worktree))
        result = self.git("push", "-q", "origin", "topic", cwd=worktree, check=False, CHECK_PRIVATE_WORDS=str(self.words))
        self.assertEqual((result.returncode, result.stderr), (0, ""))


class CheckTest(GitCase):
    def pythons(self, *names) -> dict:
        folder = Path(tempfile.mkdtemp(dir=self.work))
        for name in names:
            (folder / name).write_text("#!/bin/sh\n", encoding="utf-8")
            (folder / name).chmod(0o755)
        # A relative entry in PATH becomes absolute too, because the tests start in another folder.
        with contextlib.chdir(folder.parent):
            found = check.find_pythons([folder.name, "/nonexistent"])
        self.assertEqual({os.path.dirname(path) for path in found.values()} - {os.path.realpath(folder)}, set())
        return found

    @staticmethod
    def version(path: str) -> str:
        return Path(path).name[len("python"):]

    def test_oldest_and_newest_python(self):
        found = self.pythons("python3", "python3.9", "python3.11", "python3.12", "python3.14", "python3.14-config")
        self.assertEqual(sorted(found), [11, 12, 14])
        with mock.patch.object(check, "_version", side_effect=self.version):
            self.assertEqual(sorted(check.choose_pythons(found)[0]), [11, 14])
            self.assertEqual(check.choose_pythons(found)[1], [])

    def test_version_that_the_name_does_not_tell(self):
        """An executable called python3.14 may be another version."""
        with mock.patch.object(check, "_version", return_value="3.11"):
            versions, missing = check.choose_pythons(self.pythons("python3.11", "python3.14"))
        self.assertEqual(sorted(versions), [11])
        self.assertRegex(" ".join(missing), r"python3\.14 is Python 3\.11, not 3\.14$")
        self.assertEqual(check._version(sys.executable), "%d.%d" % sys.version_info[:2])
        self.assertEqual(check._version("/nonexistent/python3.14"), "")

    def test_missing_python_is_reported(self):
        with mock.patch.object(check, "_version", side_effect=self.version):
            for names, chosen, reason in (((), [], "3.11 is not installed"), (("python3.14",), [14], "3.11 is not installed"),
                                          (("python3.11",), [11], "no Python newer")):
                with self.subTest(names=names):
                    versions, missing = check.choose_pythons(self.pythons(*names))
                    self.assertEqual(sorted(versions), chosen)
                    self.assertIn(reason, " ".join(missing))
        with mock.patch.object(check, "_version", return_value=""):
            versions, missing = check.choose_pythons(self.pythons("python3.11", "python3.14"))
            self.assertEqual((versions, len(missing)), ({}, 2))

    @staticmethod
    def cache_env() -> dict:
        """An environment that writes and reads bytecode in the __pycache__ next to the source."""
        return {name: value for name, value in os.environ.items() if name not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}

    def write_test(self, body: str, name: str = "test_a") -> Path:
        """Write a test class A with one method into the repository."""
        (self.repo / "tests").mkdir(exist_ok=True)
        (self.repo / "tests" / "__init__.py").touch()
        path = self.repo / "tests" / f"{name}.py"
        path.write_text(f"import os, unittest\nclass A(unittest.TestCase):\n    def test_a(self):\n        {body}\n", encoding="utf-8")
        return path

    # A file rewritten within a second and with the same size would run from its old bytecode. tools/check hands this variable on to the tests.
    @mock.patch.dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    def test_failed_or_missing_tests_are_not_a_pass(self):
        def run(expected=1):
            return check.run_class(self.repo, sys.executable, check._environment(), "3", "tests.test_a.A", expected)

        module = self.write_test("self.assertTrue(True)")
        self.assertEqual(check.list_tests(self.repo, sys.executable, check._environment()), {"tests.test_a.A": 1})
        self.assertEqual(run().failure, "")
        self.assertIn("instead of 2", run(2).failure)
        with module.open("a", encoding="utf-8") as file:
            file.write("    @unittest.skip('no sandbox')\n    def test_b(self):\n        pass\n")
        result = run(2)
        self.assertEqual((result.tests, result.skipped, result.failure), (1, 1, ""))
        # The numbers come from the result object, also with colors on and with a test that prints lines like a summary.
        noisy = module.read_text(encoding="utf-8").replace("self.assertTrue(True)", "print('OK')\n        print(chr(10) + 'needs-human counts: [2, 0]')")
        module.write_text(noisy, encoding="utf-8")
        with mock.patch.dict(os.environ, FORCE_COLOR="1"), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(run(2), result)
            self.assertEqual(check.run_tests(self.repo, {11: sys.executable}, check._environment()), (True, ["1 skipped test(s) of tests.test_a.A on Python 3.11"]))
        self.write_test("self.assertTrue(False)")
        self.assertIn("AssertionError", run().failure)
        # Ending without any output is a failure too.
        for body, reason in (("os._exit(9)", "exit code 9"), ("os.kill(os.getpid(), 9)", "exit code -9"), ("os._exit(0)", "ran 0 tests instead of 1")):
            with self.subTest(body):
                self.write_test(body)
                self.assertIn(reason, run().failure)
        for text, reason in (("import no_such_module\n", "no_such_module"), ("import os\nos._exit(0)\n", "do not load")):
            with self.subTest(text):
                module.write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, reason):
                    check.list_tests(self.repo, sys.executable, check._environment())
        # unittest does not find tests in a folder without __init__.py. The missing ones are reported.
        self.write_test("self.assertTrue(True)")
        (self.repo / "tests" / "more").mkdir()
        shutil.copy(module, self.repo / "tests" / "more" / "test_c.py")
        with self.assertRaisesRegex(RuntimeError, "not loaded.*tests/more/test_c.py"):
            check.list_tests(self.repo, sys.executable, check._environment())
        (self.repo / "tests" / "more" / "__init__.py").touch()
        self.assertEqual(check.list_tests(self.repo, sys.executable, check._environment()), {"tests.more.test_c.A": 1, "tests.test_a.A": 1})

    def run_check(self, *args, skipped=(), unchecked=None, private=0, real=False, places=False) -> tuple:
        """The verdict and the record of tools/check. The result of each single check is given, but with `real` the link check and the tests really run, with this Python.

        Where the temporary repositories of these tests are does not matter, so only `places` checks whether the start is allowed there.
        """
        def later(*_args):
            self.assertEqual(private, 0, "another check ran after the check for private information had failed")

        def look_for_private(_argv):
            if isinstance(private, AssertionError):
                raise private
            return private

        replaced = [
            (check, "ROOT", self.repo), (sys, "argv", ["check", *args]), (check_private, "main", look_for_private),
            (check, "check_system_python", lambda root, python: (None, unchecked)), (check, "find_pythons", lambda folders: {}),
            (check, "choose_pythons", lambda installed: ({11: sys.executable}, [])),
        ]
        # The home folder in the user database is the real one. The pointer file in it is not read.
        replaced.append((own_folders.pwd, "getpwuid", lambda number: types.SimpleNamespace(pw_dir=os.environ["HOME"])))
        if not places:
            replaced.append((own_folders, "problem_at_start", lambda own, root: ""))
        if not real:
            replaced += [(check_links, "main", lambda root, skipped: later() or 0), (check_manuals, "main", lambda arguments, root: later() or 0), (check, "run_tests", lambda root, pythons, environment: later() or (True, list(skipped)))]
        out = io.StringIO()
        with contextlib.ExitStack() as patches:
            for target, name, value in replaced:
                patches.enter_context(mock.patch.object(target, name, value))
            patches.enter_context(contextlib.redirect_stdout(out))
            code = check.main()
        record = self.repo / ".git" / "needs-human" / "checked-trees"
        return code, out.getvalue(), record.is_file()

    def test_what_is_recorded(self):
        self.commit({"a.md": "fine\n"})
        for args, left_out, code, text in (
            ((), {"skipped": ["1 skipped test(s)"]}, 1, "FAILED: 1 skipped"), (("--available-python",), {"skipped": ["1 skipped test(s)"]}, 0, "NOT CHECKED: 1 skipped"),
            ((), {"unchecked": "is Python 3.12"}, 1, "FAILED: is Python"), (("--available-python",), {"unchecked": "is Python 3.12"}, 0, "NOT CHECKED: is Python"),
        ):
            with self.subTest(args=args, left_out=left_out):
                result = self.run_check(*args, **left_out)
                self.assertEqual((result[0], result[2]), (code, False))
                self.assertIn(text, result[1])
        self.assertEqual(self.run_check()[::2], (0, True))

    def test_private_information_stops_the_other_checks(self):
        """The output of the other checks may contain names that are not masked."""
        self.commit({"a.md": "fine\n"})
        for private in (1, 2):
            code, output, recorded = self.run_check(private=private)
            self.assertEqual((code, recorded), (1, False))
            self.assertIn("the other checks did not run", output)

    def test_a_process_that_ends_without_output_is_not_recorded(self):
        self.write_test("self.assertTrue(True)")
        self.write_test("os._exit(9)", "test_b")
        self.commit({"a.md": "fine\n"})
        code, output, recorded = self.run_check(real=True)
        self.assertEqual((code, recorded), (1, False))
        self.assertIn("--- tests.test_b.A on Python 3.11 failed\nexit code 9", output)

    def test_old_cache_is_not_run(self):
        """A source of the same size and time cannot be told from its old bytecode. The copy does not have that cache."""
        path = self.write_test("self.assertEqual(1, 1)")
        os.utime(path, (1_000_000_000, 1_000_000_000))
        run = [sys.executable, "-m", "unittest", "tests.test_a"]
        subprocess.run(run, cwd=self.repo, env=self.cache_env(), capture_output=True, check=True)
        self.write_test("self.assertEqual(1, 2)")
        os.utime(path, (1_000_000_000, 1_000_000_000))
        self.commit({".gitignore": "__pycache__/\n"})
        self.assertEqual(subprocess.run(run, cwd=self.repo, env=self.cache_env(), capture_output=True).returncode, 0)
        code, output, recorded = self.run_check(real=True)
        self.assertEqual((code, recorded), (1, False))
        self.assertIn("1 != 2", output)
        self.assertIn(str(path), output)

    def test_tools_do_not_run_an_old_cache(self):
        """The check tools do not read old bytecode of their own modules either."""
        for name in ("tools/check", "tools/check_links.py", "tools/check_manuals.py", "tools/hooks/pre-push"):
            with self.subTest(name):
                root = Path(tempfile.mkdtemp(dir=self.work))
                shutil.copytree(ROOT / "tools", root / "tools", ignore=shutil.ignore_patterns("__pycache__"))
                run = dict(cwd=root, stdin=subprocess.DEVNULL, capture_output=True, text=True, env=self.cache_env())
                for module in (root / "tools" / "check_private.py", root / "tools" / "check_links.py"):
                    text = module.read_text(encoding="utf-8")
                    old = "raise SystemExit('old cache')\n"
                    module.write_text(old + "#" * (len(text.encode()) - len(old) - 1) + "\n", encoding="utf-8")
                    os.utime(module, (1_000_000_000, 1_000_000_000))
                    subprocess.run([sys.executable, "-m", "py_compile", str(module)], check=True, **run)
                    module.write_text(text, encoding="utf-8")
                    os.utime(module, (1_000_000_000, 1_000_000_000))
                    code = f"import sys; sys.path[0] = 'tools'; import {module.stem}"
                    self.assertIn("old cache", subprocess.run([sys.executable, "-c", code], **run).stderr)
                self.assertNotIn("old cache", subprocess.run([sys.executable, str(root / name)], **run).stderr)

    def test_local_file_does_not_make_a_check_pass(self):
        """A file that git ignores is not in the commit, so it is not in the check."""
        self.write_test("import local")
        self.commit({"a.md": "[help](tmp/help.md)\n", ".gitignore": "tmp/\nlocal.py\n"})
        (self.repo / "tmp").mkdir()
        (self.repo / "tmp" / "help.md").write_text("fine\n", encoding="utf-8")
        (self.repo / "local.py").write_text("", encoding="utf-8")
        for path in ({}, {"PYTHONPATH": str(self.repo)}, {"PYTHONPATH": str(self.repo), "PYTHONSAFEPATH": "1"}):
            with self.subTest(path), mock.patch.dict(os.environ, path):
                code, output, recorded = self.run_check(real=True)
                self.assertEqual((code, recorded), (1, False))
                self.assertIn("a.md:1: tmp/help.md: no such file", output)
                self.assertIn("No module named 'local'", output)

    def test_other_folders_do_not_make_a_check_pass(self):
        """The tests and modules of the copy are used even if Python variables or packages of the user lead to another version, also in the processes that a test starts."""
        other, home = self.work / "other", self.work / "home"
        self.write_test("self.assertEqual(1, 1)")
        shutil.copytree(self.repo / "tests", other / "tests")
        code = "import site; print(site.getusersitepackages())"
        user = Path(subprocess.run([sys.executable, "-c", code], env={**os.environ, "HOME": str(home)}, capture_output=True, text=True, check=True).stdout.strip())
        for folder in (other, user):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "local.py").write_text("", encoding="utf-8")
        settings = ({"PYTHONPATH": str(other)}, {"PYTHONPATH": str(other), "PYTHONSAFEPATH": "1"}, {"PYTHONOPTIMIZE": "1"}, {"HOME": str(home)})
        child = "import subprocess, sys; self.assertEqual(subprocess.run([sys.executable, '-c', 'import local']).returncode, 0)"
        for body, reason in (("self.assertEqual(1, 2)", "1 != 2"), ("import local", "No module named 'local'"), (child, "No module named 'local'"),
                             ("assert False, 'checked'", "checked")):
            self.write_test(body)
            self.commit({"a.md": f"{body}\n"})
            for values in settings:
                with self.subTest(body=body, settings=sorted(values)), mock.patch.dict(os.environ, values):
                    code, output, recorded = self.run_check(real=True)
                    self.assertEqual((code, recorded), (1, False))
                    self.assertIn(reason, output)
        # The list of tests comes from the same environment.
        (self.repo / "tests" / "test_a.py").write_text("import local\n", encoding="utf-8")
        with mock.patch.dict(os.environ, PYTHONPATH=str(other)), self.assertRaisesRegex(RuntimeError, "No module named 'local'"):
            check.list_tests(self.repo, sys.executable, check._environment())

    def test_the_users_own_folders_are_no_place_for_the_copy(self):
        """If a real settings or state folder is the temporary folder or the checkout, the check ends before it makes a copy. It does not even try the temporary folder."""
        self.write_test("self.assertTrue(True)")
        self.commit({"a.md": "fine\n"})
        instance = self.work / "instance" / "config"
        instance.mkdir(parents=True)
        for named, temporary, reason in ((instance.parent, instance, "temporary folder"), (instance, instance, "temporary folder"), (self.repo, self.work, "checkout")):
            for name in own_folders.TEMPORARY_VARIABLES:
                with self.subTest(reason=reason, name=name), without_env(*own_folders.TEMPORARY_VARIABLES), \
                        mock.patch.dict(os.environ, {"NHCTL_INSTANCE_DIR": str(named), name: str(temporary)}), \
                        mock.patch.object(tempfile, "gettempdir", side_effect=AssertionError("tried the temporary folder")), \
                        mock.patch.object(tempfile, "mkdtemp", side_effect=AssertionError("made a copy")):
                    code, output, recorded = self.run_check(real=True, places=True)
                self.assertEqual((code, recorded), (1, False))
                self.assertIn(f"check: failed before anything was checked: the {reason} ", output)
        self.assertEqual(list(instance.iterdir()), [])

    def test_the_users_own_folders_in_the_checkout(self):
        """Files in a settings or login folder in the checkout that git does not ignore end the check before it reads or copies them. In the copy nothing would close them off."""
        # tools/check uses the real path of its own folder.
        self.repo = Path(os.path.realpath(self.repo))
        self.write_test("self.assertTrue(True)")
        self.commit({".gitignore": "tmp/\n__pycache__/\n", "a.md": "fine\n", "conf/known.yml": "x: 1\n"})
        for folder in ("local-gh", "tmp/gh", "user/.config/gh", "tmp/bin"):
            (self.repo / folder).mkdir(parents=True)
        for name in ("local-gh/hosts.yml", "tmp/gh/hosts.yml", "user/note.txt", "words.txt"):
            (self.repo / name).write_text("mark", encoding="utf-8")
        (self.work / "link").symlink_to(self.repo / "local-gh")
        own = {"GH_CONFIG_DIR": ("local-gh", str(self.repo / "local-gh"), str(self.work / "link"), "conf"), "HOME": ("user",), "CHECK_PRIVATE_WORDS": (str(self.repo / "words.txt"),),
               "CODEX_HOME": ("./conf",), **dict.fromkeys(("NHCTL_STATE_DIR", "NH_PATHS_STATE_DIR", "NH_WATCH_DIR", "CPCTL_STATE_DIR", "CP_WATCH_DIR"), ("conf",))}
        if (self.repo / "LOCAL-GH").exists():
            own["XDG_CONFIG_HOME"] = ("LOCAL-GH",)
        never = mock.patch.object(tempfile, "mkdtemp", side_effect=AssertionError("made a copy"))
        for name, value in ((name, value) for name, values in own.items() for value in values):
            with self.subTest(name=name, value=value), contextlib.chdir(self.repo), mock.patch.dict(os.environ, {name: value}), never:
                code, output, recorded = self.run_check(private=AssertionError("read the files"), places=True)
                self.assertEqual((code, recorded), (1, False))
                self.assertRegex(output, "check: failed before anything was checked: .* belongs to the user, but it is in the checkout")
        # Folders that git ignores do not get into the copy. A home folder with the nhctl of this checkout installed is fine too.
        (self.repo / "bin").mkdir()
        (self.repo / "bin" / "nhctl").touch()
        (self.repo / "tmp" / ".local" / "bin").mkdir(parents=True)
        installed, command = self.repo / "tmp" / ".local" / "bin" / "nhctl", self.repo / "bin" / "nhctl"
        # The path in the link may be written differently, as long as it is the same file: upper case, the other path of a macOS volume.
        spellings = [target for target in (command, self.repo / "BIN" / "nhctl", Path(f"/System/Volumes/Data{command}")) if target.exists()]
        for target in spellings:
            installed.unlink(missing_ok=True)
            installed.symlink_to(target)
            with self.subTest(target=target), contextlib.chdir(self.repo), \
                    mock.patch.dict(os.environ, GH_CONFIG_DIR="tmp/gh", HOME=str(self.repo / "tmp")):
                code, output, _recorded = self.run_check(places=True)
                self.assertEqual(code, 0, output)

    def test_the_tests_get_absolute_paths_of_the_users_own_folders(self):
        """The tests start in the copy. Relative paths handed on as they are would close off the wrong folders."""
        self.write_test("self.assertEqual([os.environ[name] for name in ('HOME', 'GH_CONFIG_DIR', 'NHCTL_STATE_DIR')], " + repr(
            [os.path.realpath(self.work) + path for path in ("/user", "/~/gh", "/user/state")]) + ")")
        self.commit({"a.md": "fine\n"})
        with contextlib.chdir(self.work), mock.patch.dict(os.environ, HOME="user", GH_CONFIG_DIR="~/gh", NHCTL_STATE_DIR="~/state"):
            code, output, recorded = self.run_check(real=True, places=True)
        self.assertEqual((code, recorded), (0, True), output)

    def test_worktree_in_the_folder_of_an_agent(self):
        """A checkout inside the folder of an agent is checked, also with its tmp/ as the temporary folder. The temporary folder of the tests is in the copy."""
        home = self.work / "home"
        root = home / ".codex" / "worktrees" / "a"
        root.parent.mkdir(parents=True)
        self.repo.rename(root)
        self.repo = root
        for part in ("tests/__init__.py", "tests/fixtures/instance", "templates/instance", "tools", "nhctl/former.py"):
            source, target = ROOT / part, root / part
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__")) if source.is_dir() else shutil.copy(source, target)
        (root / "tests" / "test_a.py").write_text(
            "import tempfile, unittest\nimport tests\nclass A(unittest.TestCase):\n    def test_a(self):\n"
            "        self.assertEqual(tempfile.gettempdir(), str(tests.ROOT / 'tmp'))\n", encoding="utf-8")
        self.commit({".gitignore": "tmp/\n__pycache__/\n"})
        (root / "tmp").mkdir()
        with mock.patch.dict(os.environ, HOME=str(home), TMPDIR=str(root / "tmp")), mock.patch.object(tempfile, "tempdir", None):
            code, output, recorded = self.run_check(real=True, places=True)
            self.assertEqual((code, recorded), (0, True), output)
            self.assertEqual(list((root / "tmp").iterdir()), [])
            # Other places in the folder of the agent stay closed.
            (home / ".codex" / "tmp").mkdir()
            os.environ["TMPDIR"] = str(home / ".codex" / "tmp")
            code, output, recorded = self.run_check(real=True, places=True)
            self.assertEqual(code, 1)
            self.assertIn("the temporary folder", output)

    def test_links_out_of_the_copy_are_not_followed(self):
        """The output of another check could show the content of a file that was not checked. Only the text of the link goes through the check for private information."""
        (self.work / "elsewhere.py").write_text("acmecorp = (\n", encoding="utf-8")
        cases = {"tools/a.py": "../../elsewhere.py", "tools/b.py": str(self.work / "elsewhere.py"), "tools/c.py": "none.py", "tests/more": "../..",
                 "d.md": str(self.repo / "a.md"), "e.md": "e.md"}
        self.commit({"a.md": "fine\n"})
        for name, target in cases.items():
            with self.subTest(name):
                (self.repo / name).parent.mkdir(exist_ok=True)
                (self.repo / name).symlink_to(target)
                self.commit({})
                code, output, recorded = self.run_check(real=True)
                self.assertEqual((code, recorded), (1, False))
                self.assertIn(f"nothing was recorded: {name}: a link that leads out", output)
                self.assertNotIn("acmecorp", output)
                self.commit({name: None})
        self.commit({"docs/a.md": "fine\n"})
        shutil.move(self.repo / "docs", self.work / "docs")
        (self.repo / "docs").symlink_to(self.work / "docs")
        opened = []
        with mock.patch.object(check_private, "_content", side_effect=lambda path: opened.append(str(path)) or b""):
            code, output, recorded = self.run_check()
            self.assertEqual((code, recorded), (1, False))
            self.assertIn("docs/a.md: a file in a folder that is a link", output)
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(check_private.main(["--repository", str(self.repo)]), 2)
            self.assertIn("docs/a.md: a file in a folder that is a link", err.getvalue())
        self.assertNotIn(str(self.repo / "docs" / "a.md"), opened)
        self.assertEqual((self.work / "docs" / "a.md").read_text(encoding="utf-8"), "fine\n")

    def test_every_document_of_the_repository_is_checked(self):
        """Folders with names that are skipped only in the working folder are checked too when they are in the commit."""
        self.write_test("self.assertTrue(True)")
        for name in ("docs/tmp/manual.md", "node_modules/a.md", "__pycache__/a.MD", "docs/a.markdown"):
            with self.subTest(name):
                self.commit({name: "[a](none.md)\n"})
                code, output, recorded = self.run_check(real=True)
                self.assertEqual((code, recorded), (1, False))
                self.assertIn(f"{name}:1: none.md: no such file", output)
                self.commit({name: None})

    def test_files_that_differ_from_the_commit_are_not_recorded(self):
        """Even if git status shows no change, nothing is recorded when a checked file differs from the file in the commit."""
        path = self.repo / "tests" / "test_a.py"

        def flag(name):
            self.git("update-index", name, "tests/test_a.py")
            path.write_text("changed\n", encoding="utf-8")

        def missing():
            self.git("update-index", "--skip-worktree", "tests/test_a.py")
            path.unlink()

        def filtered():
            self.git("config", "filter.local.clean", "tr F f")
            (self.repo / ".git" / "info" / "attributes").write_text("*.py filter=local\n", encoding="utf-8")
            path.write_text("Fine\n", encoding="utf-8")

        def mode():
            self.git("config", "core.fileMode", "false")
            path.chmod(0o755)

        cases = {"skip-worktree": lambda: flag("--skip-worktree"), "assume-unchanged": lambda: flag("--assume-unchanged"),
                 "missing": missing, "filter": filtered, "mode": mode}
        self.commit({"tests/test_a.py": "fine\n", "tests/test_b.py": "fine\n", "run.sh": "fine\n"})
        (self.repo / "run.sh").chmod(0o755)
        (self.repo / "link").symlink_to("tests")
        self.commit({})
        shutil.copytree(self.repo, self.work / "kept", symlinks=True)
        for name, change in cases.items():
            with self.subTest(name):
                shutil.rmtree(self.repo)
                shutil.copytree(self.work / "kept", self.repo, symlinks=True)
                change()
                self.assertEqual(self.git("status", "--porcelain").stdout, "")
                code, output, recorded = self.run_check()
                self.assertEqual((code, recorded), (0, False))
                self.assertIn("not exactly those of the commit", output)
        shutil.rmtree(self.repo)
        shutil.copytree(self.work / "kept", self.repo, symlinks=True)
        (self.repo / "new.md").write_text("fine\n", encoding="utf-8")
        self.assertEqual(self.run_check()[::2], (0, False))
        (self.repo / "new.md").unlink()
        self.assertEqual(self.run_check()[::2], (0, True))

    def test_repository_without_a_commit_is_not_recorded(self):
        (self.repo / "a.md").write_text("fine\n", encoding="utf-8")
        self.assertEqual(self.run_check()[::2], (0, False))

    def test_a_folder_inside_a_repository_is_not_recorded(self):
        self.commit({"sub/a.md": "fine\n"})
        top, self.repo = self.repo, self.repo / "sub"
        code, output, _recorded = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("not the top folder", output)
        self.assertFalse((top / ".git" / "needs-human").exists())

    def test_record_keeps_each_tree_once(self):
        repository = check_private.Repository(self.repo)
        for tree in ("a", "b", "a"):
            check.record(repository, tree)
        self.assertEqual(repository.record_file().read_text(encoding="utf-8").split(), ["b", "a"])
        with mock.patch.object(check, "KEPT_RECORDS", 2):
            check.record(repository, "c")
        self.assertEqual(repository.record_file().read_text(encoding="utf-8").split(), ["a", "c"])

    def test_scripts_that_the_system_python_cannot_read(self):
        (self.repo / "tools").mkdir()
        (self.repo / "tools" / "a.py").write_text("def broken(:\n", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIn("SyntaxError", check.check_system_python(self.repo, Path(sys.executable))[0])
            self.assertIn("missing", check.check_system_python(self.repo, Path("/nonexistent/python3"))[1])
            (self.repo / "tools" / "a.py").write_text("fine = 1\n", encoding="utf-8")
            problem, unchecked = check.check_system_python(self.repo, Path(sys.executable))
            self.assertIsNone(problem)
            self.assertRegex(unchecked, r"is Python 3\.\d+, so the scripts were not compiled with 3\.9")


class LinksTest(unittest.TestCase):
    def test_links(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "docs").mkdir()
            (root / "docs" / "b.md").write_text("# Issue forms (`form`)\n## Same\n## Same\n", encoding="utf-8")
            (root / "a.md").write_text(
                "# Top\n[ok](docs/b.md) [ok](docs/b.md#issue-forms-form) [ok](#top) [ok](docs/b.md#same-1) [ok](https://example.com/x)\n"
                "`[code](none.md)`\n```\n[code](none.md)\n```\n[a](none.md) [b](docs/b.md#none) [c](../out.md)\n",
                encoding="utf-8",
            )
            self.assertEqual(
                check_links.problems(root, check_links.markdown_files(root)),
                ["a.md:7: none.md: no such file", "a.md:7: docs/b.md#none: no such heading", "a.md:7: ../out.md: outside the repository"],
            )

    def test_local_folders_are_skipped_in_a_working_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            for name in ("a.md", "tmp/b.md", "docs/node_modules/c.md"):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).touch()
            self.assertEqual([path.name for path in check_links.markdown_files(root)], ["a.md"])
            self.assertEqual(len(check_links.markdown_files(root, skipped=())), 3)

    def test_file_that_leads_outside_the_repository(self):
        """A document outside the repository is not read: its content could show up in the output."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder, "repo").resolve()
            root.mkdir()
            Path(folder, "out.md").write_text("[a](secret.md)\n", encoding="utf-8")
            (root / "a.md").symlink_to("../out.md")
            (root / "b.md").symlink_to("none.md")
            self.assertEqual(check_links.problems(root, check_links.markdown_files(root)), ["a.md: leads outside the repository", "b.md: no such file"])

    def test_private_parts_are_not_printed(self):
        with tempfile.TemporaryDirectory() as folder:
            root, words = Path(folder, "repo").resolve(), Path(folder, "words.txt")
            root.mkdir()
            words.write_text(WORDS, encoding="utf-8")
            (root / "acmecorp.md").write_text("[a](acmecorp-plan.md) [b](/Users/" + "somebody/x.md)\n", encoding="utf-8")
            with mock.patch.dict(os.environ, CHECK_PRIVATE_WORDS=str(words)), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(check_links.main(root), 1)
        self.assertIn("*** no such file", out.getvalue())
        self.assertNotRegex(out.getvalue().lower(), "acme|somebody")


class ManualsTest(unittest.TestCase):
    """tools/check_manuals.py"""

    ENGLISH = (
        "# Setup\n\n## 1. Install\n\n```bash\n# Copy the folder\ncp -R <tool-dir>/a <folder>   # once\n"
        "nhctl issue set 1 --on \"at <hour>\" \\\n  --body \"Same question as #40\"\n```\n\n```text diagram\nA step ─→ `nhctl issue show`, then `a.py --json` ─→ `done`\n```\n\n- One\n- Two\n\n### Check\n\n| A |\n| --- |\n| b |\n\n```text\nAgent  app\n<!-- a mark -->\n```\n"
    )

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.original, self.translation = self.root / "docs/manual/en/setup.md", self.root / "docs/manual/ko/setup.md"
        for path in (self.original, self.translation):
            path.parent.mkdir(parents=True)
        self.original.write_text(self.ENGLISH, encoding="utf-8")
        self.translate()

    def translate(self, *changes, first=None, text=None):
        """Writes a correct translation with the given replacements."""
        digest = hashlib.sha256(self.original.read_bytes()).hexdigest()
        text = text or self.ENGLISH
        for old, new in (("# Setup", f"# {KOREAN}"), ("Copy the folder", KOREAN), ("<folder>   # once", f"<{KOREAN}> # {KOREAN}"), ("<hour>", f"<{KOREAN}>"), ("Same question as #40", f"#40 {KOREAN}"), ("A step", KOREAN), *changes):
            self.assertIn(old, text)
            text = text.replace(old, new)
        first = f"<!-- Translated from docs/manual/en/setup.md, SHA-256 {digest} -->" if first is None else first
        self.translation.write_text(f"{first}\n{text}", encoding="utf-8")

    def run_tool(self, *arguments):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = check_manuals.main(list(arguments), self.root)
        return code, out.getvalue().splitlines()

    @staticmethod
    def diagram():
        """The diagram of the translation."""
        return f"```text diagram\n{KOREAN} ─→ `nhctl issue show`, then `a.py --json` ─→ `done`\n```\n"

    def test_translation_that_matches(self):
        self.assertEqual(self.run_tool("--strict"), (0, ["check_manuals: 0 difference(s) in 1 manuals"]))

    def test_differences(self):
        """Each is found, is a warning by default and an error with --strict."""
        for changes, expected in (
            ([("## 1. Install", "### 1. Install")], "docs/manual/ko/setup.md:4: a heading of level 3, but level 2 in docs/manual/en/setup.md:3"),
            ([("- Two\n", "* Two\n")], "docs/manual/ko/setup.md:18: a list item that starts with '* ', but a list item that starts with '- ' in docs/manual/en/setup.md:17"),
            ([("- Two\n", "  - Two\n")], "docs/manual/ko/setup.md:18: a list item that starts with '  - ', but a list item that starts with '- ' in docs/manual/en/setup.md:17"),
            ([("- Two\n", "\nTwo\n")], "docs/manual/ko/setup.md:19: a paragraph, but a list item that starts with '- ' in docs/manual/en/setup.md:17"),
            ([("- Two\n", "- Two\n\nMore\n")], "docs/manual/ko/setup.md:20: a paragraph, but the end of the section in docs/manual/en/setup.md:17"),
            ([("- One\n", "---\n\n- One\n")], "docs/manual/ko/setup.md:17: a line across the page, but a list item that starts with '- ' in docs/manual/en/setup.md:16"),
            ([("### Check\n", "")], "docs/manual/ko/setup.md: 2 headings, but 3 in docs/manual/en/setup.md"),
            ([("- Two\n", "- Two\n\n### More\n")], "docs/manual/ko/setup.md: 4 headings, but 3 in docs/manual/en/setup.md"),
            ([("- Two\n", "")], "docs/manual/ko/setup.md:17: the end of the section, but a list item that starts with '- ' in docs/manual/en/setup.md:17"),
            ([("| b |\n", "")], "docs/manual/ko/setup.md:25: a code block (text), but a line of a table (columns: 1) in docs/manual/en/setup.md:23"),
            ([("cp -R", "cp -r")], "docs/manual/ko/setup.md:8: another code than in docs/manual/en/setup.md:7"),
            ([("<tool-dir>", "<other-dir>")], "docs/manual/ko/setup.md:8: another code than in docs/manual/en/setup.md:7"),
            ([("issue set 1", "issue set 2")], "docs/manual/ko/setup.md:9: another code than in docs/manual/en/setup.md:8"),
            ([(f"\"at <{KOREAN}>\"", f"\"{KOREAN}\"")], "docs/manual/ko/setup.md:9: another code than in docs/manual/en/setup.md:8"),
            ([("\\\n", "\\  \n")], "docs/manual/ko/setup.md:9: another code than in docs/manual/en/setup.md:8"),
            ([("\\\n", f"\\ # {KOREAN}\n")], "docs/manual/ko/setup.md:9: another code than in docs/manual/en/setup.md:8"),
            ([("\\\n", "\\\n\n")], "docs/manual/ko/setup.md:6: 5 lines of code, but 4 in docs/manual/en/setup.md:5"),
            ([("\\\n", f"\\\n# {KOREAN}\n")], "docs/manual/ko/setup.md:6: 5 lines of code, but 4 in docs/manual/en/setup.md:5"),
            ([(f"# {KOREAN}\ncp -R", "# Move the folder\ncp -R")], "docs/manual/ko/setup.md:7: another code than in docs/manual/en/setup.md:6"),
            ([(f" # {KOREAN}\nnhctl", "\nnhctl")], "docs/manual/ko/setup.md:8: another code than in docs/manual/en/setup.md:7"),
            ([("\n  --body", "\n--body")], "docs/manual/ko/setup.md:10: another code than in docs/manual/en/setup.md:9"),
            ([("nhctl issue set", "nhctl whoami\nnhctl issue set")], "docs/manual/ko/setup.md:6: 5 lines of code, but 4 in docs/manual/en/setup.md:5"),
            ([("```text diagram", "```text")], "docs/manual/ko/setup.md:13: a code block (text), but a code block (text diagram) in docs/manual/en/setup.md:12"),
            ([("Agent  app", f"{KOREAN}  app")], "docs/manual/ko/setup.md:27: another code than in docs/manual/en/setup.md:26"),
            ([("<!-- a mark -->", f"<!-- {KOREAN} -->")], "docs/manual/ko/setup.md:28: another code than in docs/manual/en/setup.md:27"),
            ([("issue show", "issue list")], "docs/manual/ko/setup.md:14: another code than in docs/manual/en/setup.md:13"),
            ([(" --json", "")], "docs/manual/ko/setup.md:14: another code than in docs/manual/en/setup.md:13"),
            ([("─→ `done`", "`done`")], "docs/manual/ko/setup.md:14: another code than in docs/manual/en/setup.md:13"),
            ([("`nhctl issue show`, then `a.py --json` ─→ `done`", "`done` ─→ `nhctl issue show`, then `a.py --json`")], "docs/manual/ko/setup.md:14: another code than in docs/manual/en/setup.md:13"),
            ([("`nhctl issue show`", "nhctl issue show")], "docs/manual/ko/setup.md:14: a command, option or file name in a diagram has to be in backticks"),
            ([(self.diagram(), "")], "docs/manual/ko/setup.md:14: a list item that starts with '- ', but a code block (text diagram) in docs/manual/en/setup.md:12"),
            ([(self.diagram(), ""), ("- One\n- Two\n", f"- One\n- Two\n\n{self.diagram()}")], "docs/manual/ko/setup.md:14: a list item that starts with '- ', but a code block (text diagram) in docs/manual/en/setup.md:12"),
            ([("-->\n```\n", "-->\n")], "docs/manual/ko/setup.md:26: a code block without an end"),
        ):
            with self.subTest(expected):
                self.translate(*changes)
                self.assertEqual(self.run_tool(), (0, [expected, "check_manuals: 1 difference(s) in 1 manuals (warnings)"]))
                self.assertEqual(self.run_tool("--strict"), (1, [expected, "check_manuals: 1 difference(s) in 1 manuals"]))

    def test_markdown_that_is_not_read(self):
        """It is reported in either language, because a difference in it would not be noticed."""
        block = "a code block has to start where the text around it starts, and has only ``` and a language"
        item = "a list item has to start where the text around it starts, with one space after its mark and then text"
        paragraph = "a paragraph has to start where the text around it starts. Put code between two lines with ```"
        end = "a line of a table has to end with |, without two \\"
        for line, text, what in (
            (1, "   ### More", "a heading has to start at the beginning of the line"),
            (3, "- More\n\n  ### More", "a heading has to start at the beginning of the line"),
            (2, "More\n----", "an underlined heading. Write it with #"),
            (1, "> ## More", "a quotation"),
            (1, "> ```sh\n> nhctl whoami\n> ```", "a quotation"),
            (1, "- ### More", item),
            (1, "- ```sh", item),
            (1, "- - More", item),
            (1, "-     nhctl whoami", item),
            (1, "1.  More", item),
            (1, "-\n  More", item),
            (1, "- \n  More", item),
            (1, "* * *", item),
            (1, "- > More", item),
            (1, "- [x] More", item),
            (2, "More\n  ***", "a line across the page has to start where the text around it starts"),
            (2, "- More\n    - More", item),
            (1, "    nhctl whoami", paragraph),
            (3, "- More\n\n      nhctl whoami", paragraph),
            (2, "---\n    nhctl whoami", paragraph),
            (3, "- More\n\n More", paragraph),
            (1, "    ```sh\n    nhctl whoami\n    ```", f"the first line of {block}"),
            (5, "- More\n\n```sh\n  nhctl whoami\n  ```", "the end of a code block has to start where its first line starts"),
            (3, "```sh\nnhctl whoami\n    ```", "the end of a code block has to start where its first line starts"),
            (4, "- More\n\n  ```sh\nnhctl whoami\n  ```", "a line of code has to start where the first line of its block starts, or after that"),
            (1, "```nhctl whoami``` more", f"the first line of {block}"),
            (1, "```sh\nnhctl whoami\n~~~", "a code block without an end"),
            (2, "| More |\n| more |", "a table has to start with a line of titles, and then | --- | with a --- for each column"),
            (2, "| More |\n| -- - |", "a table has to start with a line of titles, and then | --- | with a --- for each column"),
            (2, "| More | more |\n| --- |  |", "a table has to start with a line of titles, and then | --- | with a --- for each column"),
            (2, "| More |", "a table has to start with a line of titles, and then | --- | with a --- for each column"),
            (2, "More | more\n--- | ---\na | b", "a table has to start with a line of titles, and then | --- | with a --- for each column"),
            (2, "| More | more |\n| --- |", "a line of a table has to have as many columns as the first one"),
            (3, "| More |\n| --- |\n| a | b |", "a line of a table has to have as many columns as the first one"),
            (2, "More\n| More |\n| --- |", "a table has to stand between empty lines"),
            (3, "| More |\n| --- |\n| a", end),
            (3, "| More |\n| --- |\n| a \\\\| b |", end),
            (2, "More\n01. More", "the number of a list item without a 0 in front"),
            (4, "| More |\n| --- |\n| more |\nmore", "a table has to stand between empty lines"),
            (3, "| More |\n| --- |\n2. More", "a table has to stand between empty lines"),
            (1, "<pre>nhctl whoami</pre>", "HTML"),
            (1, "More <!-- nhctl whoami -->", "HTML"),
            (1, "-\tnhctl whoami", "a tab"),
        ):
            for name, changed in (("docs/manual/en/setup.md", self.original), ("docs/manual/ko/setup.md", self.translation)):
                with self.subTest(text, name=name):
                    self.original.write_text(self.ENGLISH, encoding="utf-8")
                    self.translate()
                    before = changed.read_text(encoding="utf-8")
                    changed.write_text(f"{before}\n{text}\n", encoding="utf-8")
                    expected = f"{name}:{before.count(chr(10)) + 1 + line}: {what}"
                    code, output = self.run_tool("--strict")
                    self.assertEqual(code, 1)
                    self.assertIn(expected, output)

    def test_markdown_that_is_read(self):
        """Paragraphs and code in list items, lists in lists, and lines that go on, also with a number or without the indentation."""
        text = (
            "- Two\n\n  More\n\n  - Three\n    more\n\n    More `<a>` and ``<b> ` <c>``\n  - Four\n1. Five\n\n   ```sh\n   nhctl whoami\n\n     # more\n   ```\n2. Six\n   ends in\n   2030. More\nand more\n\n"
            "More\n2030. More\n- Seven\n\n---\n\n|| a \\| b |\n| :-- | - |\n| - | |\n"
        )
        self.original.write_text(self.ENGLISH.replace("- Two\n", text), encoding="utf-8")
        self.translate(("- Two\n", text))
        self.assertEqual(self.run_tool("--strict"), (0, ["check_manuals: 0 difference(s) in 1 manuals"]))
        self.translate(("- Two\n", text.replace("- Seven", "\nSeven")))
        self.assertIn("docs/manual/ko/setup.md:42: a paragraph, but a list item that starts with '- ' in docs/manual/en/setup.md:40", self.run_tool()[1])

    def test_lines_of_code(self):
        """Only a comment, a text for people and a placeholder may differ, and only when the Korean line has Korean text there."""
        for language, english, korean, same in (
            ("bash", "a  # one", f"a # {KOREAN}", True),
            ("bash", "a  # one", "a  # two", False),
            ("bash", "a  # one", f"b  # {KOREAN}", False),
            ("bash", "a", f"a  # {KOREAN}", False),
            ("json", "a  # one", f"a  # {KOREAN}", False),
            ("bash", 'a --title "Is \\"PR #21\\" done?" --file one', f'a --title "Is \\"PR #21\\" {KOREAN}?" --file two', False),
            ("bash", 'a "\\"PR #21" --file one', f'a "\\"PR #21" --file {KOREAN}', False),
            ("bash", "a b\\ #12", f"a b\\ #{KOREAN}", False),
            ("bash", "a 'b\\' # one", f"a 'b\\' # {KOREAN}", True),
            ("bash", "cat <<'END'\n# choice A\nEND", "cat <<'END'\n# choice B\nEND", False),
            ("yaml", "a: |\n  #12", "a: |\n  #43", False),
            ("bash", 'a --body "One"', f'a --body "{KOREAN}"', True),
            ("bash", 'a --body "One $one"', f'a --body "{KOREAN} $two"', False),
            ("bash", 'a --body "One $(one)"', f'a --body "{KOREAN}"', False),
            ("bash", 'a --body "One `one`"', f'a --body "{KOREAN}"', False),
            ("bash", "a --body 'One $one'", f"a --body '{KOREAN}'", True),
        ):
            with self.subTest(english, korean=korean):
                self.original.write_text(f"{self.ENGLISH}\n```{language}\n{english}\n```\n", encoding="utf-8")
                self.translate((f"```{language}\n{english}\n", f"```{language}\n{korean}\n"), text=self.original.read_text(encoding="utf-8"))
                self.assertEqual(self.run_tool("--strict")[0], 0 if same else 1)

    def test_columns_of_a_table(self):
        self.translate(("| A |\n| --- |\n| b |\n", "| A | B |\n| --- | --- |\n| b | c |\n"))
        self.assertIn("docs/manual/ko/setup.md:22: a line of a table (columns: 2), but a line of a table (columns: 1) in docs/manual/en/setup.md:21", self.run_tool()[1])

    def test_code_that_leaves_a_list(self):
        """The lines are the same, but the text of the item begins further left, so the code has another indentation."""
        self.original.write_text(f"{self.ENGLISH}\n- One\n\n  ```\n  a\n  ```\n", encoding="utf-8")
        self.translate(("  ```\n  a\n  ```\n", "```\n  a\n```\n"), text=self.original.read_text(encoding="utf-8"))
        self.assertIn("docs/manual/ko/setup.md:33: a code block (no language), but a code block (no language) after 2 spaces in docs/manual/en/setup.md:32", self.run_tool()[1])

    def test_order_in_a_diagram(self):
        """Between two arrows the order of the words depends on the language."""
        self.translate(("`nhctl issue show`, then `a.py --json`", f"`a.py --json`, {KOREAN} `nhctl issue show`"))
        self.assertEqual(self.run_tool("--strict")[0], 0)

    def test_original_changed(self):
        self.original.write_text(self.ENGLISH.replace("# Setup", "# Setting up"), encoding="utf-8")
        self.assertEqual(self.run_tool("--strict")[1][0], "docs/manual/ko/setup.md:1: docs/manual/en/setup.md has changed since it was translated")
        self.assertEqual(self.run_tool("--update", "docs/manual/ko/setup.md")[1], ["docs/manual/ko/setup.md: updated", "check_manuals: 0 difference(s) in 1 manuals"])
        self.assertEqual(self.run_tool("--strict")[0], 0)

    def test_first_line(self):
        for first in ("", "<!-- Translated from README.md, SHA-256 " + "0" * 64 + " -->", "<!-- Translated from docs/manual/en/setup.md -->"):
            with self.subTest(first):
                self.translate(first=first)
                code, output = self.run_tool("--strict")
                self.assertEqual(code, 1)
                self.assertIn("docs/manual/ko/setup.md:1: the first line has to be", output[0])
                self.assertEqual(self.run_tool("--update", "docs/manual/ko/setup.md")[1][-1], "check_manuals: 0 difference(s) in 1 manuals")
                self.assertEqual(self.translation.read_text(encoding="utf-8").count("Translated from"), 1)

    def test_update_needs_the_same_structure(self):
        """The hash would hide that the content was not brought in line."""
        self.translate(("cp -R", "cp -r"))
        self.original.write_text(self.ENGLISH.replace("- Two", "- Two more"), encoding="utf-8")
        before = self.translation.read_bytes()
        self.assertIn("not updated", self.run_tool("--update", "docs/manual/ko/setup.md")[1][0])
        self.assertEqual(self.translation.read_bytes(), before)

    def test_update_changes_only_the_files_that_are_named(self):
        """The warning about another manual that nobody has translated yet stays."""
        other = self.root / "docs/manual/en/commands.md"
        other.write_text("# Commands\n", encoding="utf-8")
        (self.root / "docs/manual/ko/commands.md").write_text(f"<!-- Translated from docs/manual/en/commands.md, SHA-256 {'0' * 64} -->\n# {KOREAN}\n", encoding="utf-8")
        self.original.write_text(self.ENGLISH.replace("- Two", "- Two more"), encoding="utf-8")
        output = self.run_tool("--update", "./docs/manual/ko/setup.md")[1]
        self.assertEqual(output[:2], ["docs/manual/ko/setup.md: updated", "docs/manual/ko/commands.md:1: docs/manual/en/commands.md has changed since it was translated"])
        self.assertEqual(self.run_tool("--strict")[0], 1)
        for wrong in ([], ["docs/manual/en/setup.md"], ["setup.md"]):
            with self.subTest(wrong), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
                self.run_tool("--update", *wrong)
            self.assertEqual(stopped.exception.code, 2)

    def test_missing_files(self):
        self.translation.unlink()
        self.assertEqual(self.run_tool(), (0, ["docs/manual/ko/setup.md: there is no Korean version of docs/manual/en/setup.md", "check_manuals: 1 difference(s) in 1 manuals (warnings)"]))
        self.translate()
        self.original.unlink()
        self.assertEqual(self.run_tool(), (1, ["docs/manual/ko/setup.md: its original docs/manual/en/setup.md does not exist", "check_manuals: 1 difference(s) in 1 manuals"]))

    def test_readme_is_compared_too(self):
        (self.root / "README.md").write_text("# A\n", encoding="utf-8")
        self.assertEqual(self.run_tool("--strict")[1][0], "README.ko.md: there is no Korean version of README.md")


if __name__ == "__main__":
    unittest.main()
