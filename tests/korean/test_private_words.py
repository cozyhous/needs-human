"""The check for private information with Korean text: particles directly after a word, and syllables written in parts.

All names and words are made up. Examples that a structural rule would find are written in parts, so that this file passes.
"""

from __future__ import annotations

import json
import unicodedata
import unittest
import urllib.parse

from tests.test_tools import check_private, html_codes

WORDS = """\\bacmecorp\\b
name: Junho Vale
name: 가온 해솔
"""


class WordsTest(unittest.TestCase):
    def found(self, text: str) -> list:
        return [str(item) for item in check_private.Checker(check_private.Words(WORDS)).text("a.md", text, korean=True)]

    def test_particle_or_word_without_a_space(self):
        for text, line in (("AcmeCorp에서", 1), ("회사는AcmeCorp", 1), ("Junho Vale이", 2), ("담당은Junho Vale", 2), ("가온해솔이", 3), ("담당은가온해솔", 3)):
            with self.subTest(text):
                self.assertIn(f"a.md:1: private word (line {line} of the list)", self.found(text))

    def test_every_way_to_write_a_name(self):
        name = "가온 해솔"
        decomposed = unicodedata.normalize("NFD", name)
        self.assertNotEqual(decomposed, name)
        for text in (name, "가온해솔", "해솔 가온", "가 온 해 솔", "가온/해솔", "가온%2F해솔", "가\u200b온 해솔", decomposed, urllib.parse.quote(name), urllib.parse.quote(decomposed),
                     json.dumps(name), json.dumps(decomposed), html_codes(name), html_codes(decomposed)):
            with self.subTest(ascii(text)):
                self.assertEqual(self.found(f"%0A\n{text}\nend"), ["a.md:2: private word (line 3 of the list)"])
        self.assertEqual(self.found("가온 및 해솔"), [])

    def test_hidden_characters_between_the_parts_of_a_syllable(self):
        for code in (0x200B, 0x2060, 0xAD, 0xFE0F, 0xE0101, 0x34F, 0x3164, 0xFFA0, 0x115F, 0x180B, 0x1, 0x7F):
            for text in ("가온해솔", unicodedata.normalize("NFD", "가온해솔")):
                with self.subTest(code=hex(code), text=ascii(text)):
                    self.assertEqual(self.found(chr(code).join(text)), ["a.md:1: private word (line 3 of the list)"])

    def test_the_list_in_another_form(self):
        words = check_private.Words("\ufeff" + unicodedata.normalize("NFD", "가온상사\nname: 가온 해솔"))
        self.assertEqual([number for _start, _end, number in words.search("가온상사 해솔가온")], [1, 2])


class StructureTest(unittest.TestCase):
    def test_korean_next_to_the_text(self):
        key, host = "SHOP" + "-123", "github" + ".com/"
        cases = {
            "home path": ("/Users/" + "가온/work", "경로는/Users/" + "junho", "경로는/users/" + "junho"),
            "issue-tracker key": (f"{key}에서", f"이슈{key}"),
            "GitHub repository that is not on the allow list": (f"저장소는 {host}" + "junho/secret", f"저장소는{host}" + "junho/secret"),
            "UUID": ("값은0f8fad5b-d9cb-469f" + "-a165-70867728950e입니다",),
            "credential": ("토큰은ghp_" + "a1b2c3d4e5f6g7h8i9",),
        }
        for rule, texts in cases.items():
            for text in texts:
                with self.subTest(text):
                    checker = check_private.Checker(check_private.Words())
                    self.assertIn(rule, [item.rule for item in checker.text("a.md", text, korean=True)])


if __name__ == "__main__":
    unittest.main()
