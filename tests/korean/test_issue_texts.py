"""With `language: ko`, nhctl writes what the Korean-only version wrote, to the byte."""

import json
import re
import unittest
from pathlib import Path

from nhctl.text import LANGUAGES
from tests.helpers import language
from tests.korean import scenario

RECORDED = Path(__file__).with_name("issue_texts.json")


class IssueTextsTest(unittest.TestCase):
    maxDiff = None

    def test_same_as_recorded(self):
        with language("ko"):
            played = scenario.run()
        recorded = json.loads(RECORDED.read_text(encoding="utf-8"))
        self.assertEqual([case["case"] for case in played], [case["case"] for case in recorded])
        for now, before in zip(played, recorded):
            with self.subTest(case=now["case"]):
                self.assertEqual(now["writes"], before["writes"])

    def test_languages_are_not_mixed(self):
        """With English input, `en` writes no Korean, and under `ko` nhctl still prints English only."""
        english = scenario.with_english_input()
        with language("en"):
            for case in english.run():
                with self.subTest(setting="en", case=case["case"]):
                    self.assertNotRegex(json.dumps(case, ensure_ascii=False), scenario.HANGUL)
        with language("ko"):
            played = english.run()
        for case in played:
            with self.subTest(setting="ko", case=case["case"]):
                self.assertNotRegex(case["output"], scenario.HANGUL)
        self.assertRegex(json.dumps(played, ensure_ascii=False), scenario.HANGUL)

    def test_every_text_is_written(self):
        """A text that the scenario never makes nhctl write would not be compared."""
        with language("en"):
            english = scenario.with_english_input().run()
        read_only = {"name", "form_project", "form_priority", "form_blocking", "form_blocking_yes", "form_blocking_no", "form_receiver", "merge_word", "approval_word", "greeting", "undecided_sentence", "undecided_text", "undecided_state", "undecided_part", "merge_gap",
                     "other_object", "number_joint", "number_list", "undecided_words", "question_words"}
        # They go into the prompts of the operator bot (`config render`), not into an issue. tests/test_config.py checks them.
        for_prompts = {"conclusion_line", "request_fields", "form_requested_by", "form_requested_by_owner", "merge_title", "waiting_line"}
        # `nhctl setup` writes them, and the Korean-only version had no such command.
        for_setup = {"trial_title", "trial_body"}
        for setting, cases in (("ko", json.loads(RECORDED.read_text(encoding="utf-8"))), ("en", english)):
            written = [str(part) for case in cases for write in case["writes"] for part in write]
            for name, value in vars(LANGUAGES[setting]).items():
                if name in read_only | for_prompts | for_setup:
                    continue
                for text in value.values() if isinstance(value, dict) else [value]:
                    pattern = re.compile(".+?".join(re.escape(part) for part in re.split(r"\{\w+\}", text)))
                    with self.subTest(setting=setting, name=name):
                        self.assertTrue(any(map(pattern.search, written)), text)

    def test_issue_of_the_trial(self):
        for setting, texts in LANGUAGES.items():
            title, body = (text.format(mark="nh-trial-1") for text in (texts.trial_title, texts.trial_body))
            with self.subTest(setting=setting):
                self.assertEqual((title.count("nh-trial-1"), body.count("nh-trial-1"), body.count("\n- ")), (1, 1, 2))
                self.assertEqual([bool(re.search(scenario.HANGUL, text)) for text in (title, body)], [setting == "ko"] * 2)
