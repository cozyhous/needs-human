"""Korean phrases that the watch scripts of the operator bot read. They are read whatever the setting `language` is."""

from __future__ import annotations

import json
import re
import time
import unittest

from tests.helpers import ago
from tests.test_watch import OPERATOR, DecisionCase, RegisteredQuestionCase, WatchCase


class RegisteredQuestionTest(RegisteredQuestionCase):
    """Only registered questions are left out. A question that differs even a little is reported."""

    QUESTION = re.compile(r"\?|까요|할지|주세요")
    ASK = "장바구니 수량 제한 PR #71을 main에 머지할까요?"
    ISSUE = {
        "number": 12, "title": ASK, "type": "approval", "state": "open", "status": "needs-human",
        "body": "### 승인할 실행\n\nhttps://github.com/shop/app/pull/71 을 checks가 통과하면 배포 전에 main에 머지\n\n"
                "- 쿠폰을 한 주문에 한 장만 쓰게 해도 될까요?",
    }
    QUESTIONS = {
        "number": 13, "title": "장바구니 규칙", "type": "decision", "state": "open", "status": "needs-human",
        "body": "### 결정할 질문\n\n- 쿠폰을 한 주문에 한 장만 쓰게 해도 될까요?\n- 켜도 될까요?\n- ~~품절 상품을 목록에서 숨겨도 될까요?~~\n\n"
                "### 배경\n\n남은 상품 수를 목록에 보여 줘도 될까요?\n",
    }

    def test_registered(self):
        ask = self.ASK
        for message in (
            f"리뷰가 끝났습니다.\n\n{ask}\n{self.URL}12",
            f"**{ask}** ({self.URL}12)",
            f"{ask} [decisions#12]({self.URL}12)",
            f"[decisions #12]({self.URL}12)에서 답해 주세요.",
            "답은 decisions **#12** 에서 결정해 주세요.",
            f"검증을 마쳤습니다.\n\n- PR: https://github.com/shop/app/pull/71\n- 승인 요청: {self.URL}12\n\n{ask}",
            f"{ask}\n답은 decisions#12 에서 기다립니다.",
            f"checks가 모두 통과했습니다. 리뷰 지적을 반영했습니다.\n\n승인 요청은 decisions#12에 등록했습니다.\n\n{ask}",
        ):
            with self.subTest(message):
                self.assertTrue(self.registered(message))

    def test_not_registered(self):
        for reason, message in {
            "별개의 요청": "decisions#12와 별개로 배포도 승인해 주세요.",
            "같은 번호의 다른 행동": "decisions#12\n장바구니 수량 제한 PR #71을 배포할까요?",
            "다른 행동이 덧붙음": "decisions#12\n장바구니 수량 제한 PR #71을 머지하고 배포할까요?",
            "다른 PR": "decisions#12\n장바구니 수량 제한 PR #72를 main에 머지할까요?",
            "다른 PR 이 섞임": "decisions#12\n장바구니 수량 제한 PR #71과 #72를 main에 머지할까요?",
            "다른 저장소": "decisions#12\n장바구니 수량 제한 shop/web#71을 main에 머지할까요?",
            "다른 브랜치": "decisions#12\n장바구니 수량 제한 PR #71을 release에 머지할까요?",
            "조건이 붙음": "decisions#12\n장바구니 수량 제한 PR #71을 checks가 통과하면 main에 머지할까요?",
            "이슈의 낱말로 순서를 바꿈": "decisions#12\n장바구니 수량 제한 PR #71을 checks가 통과하기 전에 배포와 함께 main에 머지할까요?",
            "시점을 물음": "decisions#12\n장바구니 수량 제한 PR #71을 지금 머지할까요?",
            "미루자고 함": "decisions#12\n장바구니 수량 제한 PR #71의 머지를 미뤄도 될까요?",
            "번호 없음": "decisions#12\nmain에 머지할까요?",
            "두 번째 질문": f"decisions#12\n{self.ASK}\n배송비 안내도 바꿀까요?",
            "질문 문형이 아닌 부탁": f"decisions#12\n{self.ASK}\n지난 할인 배너도 내리려는데 괜찮으면 말씀해 주십시오.",
            "머지를 맡기는 부탁": "decisions#12\n장바구니 수량 제한 PR #71을 머지해 주세요.",
            "머지 방식": "decisions#12\n장바구니 수량 제한 PR #71을 squash 머지할까요?",
            "그사이 바뀌었을 수 있는 상태": "decisions#12\n장바구니 수량 제한 PR #71을 지금 내용 그대로 머지할까요?",
            "이슈의 다른 글 옆에 있는 문장": "decisions#12\n쿠폰을 한 주문에 한 장만 쓰게 해도 될까요?",
            "제목에 없는 말": f"decisions#12\n결제 {self.ASK}",
            "참조 없음": self.ASK,
            "저장소를 모르는 번호": f"#12\n{self.ASK}",
            "조건을 앞줄에 씀": f"decisions#12\nchecks가 실패해도\n{self.ASK}",
            "조건을 앞 문단에 씀": f"decisions#12\n\nchecks가 실패해도\n\n{self.ASK}",
            "조건을 뒤에 씀": f"decisions#12\n{self.ASK}\n\n단, 운영에도 바로 배포합니다.",
            "조건을 같은 문단에 씀": f"decisions#12\n{self.ASK} 운영에도 바로 배포됩니다.",
            "뒷줄의 부탁": f"decisions#12\n{self.ASK}\n운영 배포도 승인 바랍니다.",
            "뒤 문단의 부탁": f"decisions#12\n{self.ASK}\n\n운영 배포도 승인 바랍니다.",
            "마침표가 있는 승인 요청": f"decisions#12\n{self.ASK}\n\n운영 배포도 승인 요청드립니다.",
            "승인이 필요하다는 말": f"decisions#12\n{self.ASK}\n\n운영 배포 승인도 필요합니다.",
            "알고 싶다는 말": f"decisions#12\n{self.ASK}\n\n운영 배포를 해도 되는지 알고 싶습니다.",
            "낱말로 거를 수 없는 부탁": f"decisions#12\n{self.ASK}\n\n운영 배포는 오너가 직접 합니다.",
            "조건으로 바라는 허용": f"decisions#12\n{self.ASK}\n\n운영 배포도 허용해 주시면 바로 진행할 수 있습니다.",
            "조건으로 바라는 행동": f"decisions#12\n{self.ASK}\n\n기기에서 직접 로그인해 주시면 다음 단계로 넘어갈 수 있습니다.",
            "완료에 섞인 바람": f"decisions#12\n{self.ASK}\n\n로그인만 해 주시면 되도록 준비를 마쳤습니다.",
            "행동을 기다리는 상태": f"decisions#12\n{self.ASK}\n\n로그인 화면을 열었습니다.",
            "선택지를 알리는 말": f"decisions#12\n{self.ASK}\n\nA안과 B안을 문서에 정리했습니다.",
            "다른 PR 의 보고": f"decisions#12\n{self.ASK}\n\nPR #72 리뷰를 완료했습니다.",
            "방법이 없다는 말": f"decisions#12\n{self.ASK}\n\n키가 없어 운영에 배포할 방법이 없습니다.",
            "이어서 하겠다는 말": f"decisions#12\n{self.ASK}\n\n이어서 운영에 배포하겠습니다.",
            "질문 앞의 상태": f"decisions#12\nchecks가 실패했습니다. {self.ASK}",
            "앞서 물은 질문": f"decisions#12\n{self.ASK}\n\n운영 배포도 앞에서 물었습니다.",
            "끝맺지 않은 요청": f"decisions#12\n{self.ASK}\n\n검증을 마쳤습니다.\n\n- 운영 배포 승인 필요",
            "따로 기다리는 답": f"decisions#12\n환불 기한도 아직 답을 받지 못했습니다.\n\n{self.ASK}",
            "링크 글자의 다른 요청": f"[배포도 승인]({self.URL}12)에서 답해 주세요.",
            "링크 글자와 PR 이 다름": "decisions#12\n장바구니 수량 제한 [shop/web#71](https://github.com/shop/app/pull/71)을 머지할까요?",
            "링크 글자의 다른 행동": "decisions#12\n장바구니 수량 제한 [PR #71 배포](https://github.com/shop/app/pull/71)을 머지할까요?",
            "PR 이 아닌 링크": "decisions#12\n장바구니 수량 제한 [PR #71](https://github.com/shop/web/issues/71)을 머지할까요?",
            "글자와 주소가 다른 링크": f"[decisions#13]({self.URL}12)에서 답해 주세요.",
            "다른 저장소의 이슈": f"https://github.com/alice/other/issues/12\n{self.ASK}",
            "두 언어가 섞인 문장": "decisions#12\nShall I 장바구니 수량 제한 PR #71을 main에 머지할까요?",
            "두 언어가 섞인 안내": "답은 decisions#12 에서 Waiting for an answer.",
        }.items():
            with self.subTest(reason):
                self.assertFalse(self.registered(message))

    def test_question_in_other_words(self):
        link = "https://github.com/shop/app/pull/71"
        plain, main = "PR #71을 머지할까요?", "PR #71을 main에 머지할까요?"
        for title, body, question in (
            ("PR #71 머지", link, plain),
            ("PR #71을 main에 머지", f"{link} 을 main에 머지합니다.", main),
            ("PR #71 머지 (테스트 수정 후)", link, plain),
            ("PR #71 머지 (시뮬레이션)", f"{link}\n\n머지 시뮬레이션을 수행합니다. 원격에는 반영하지 않습니다.", plain),
            ("PR #71 머지", f"{link} 을 main에 머지하지 않고 release에 머지한다.", main),
            ("PR #71 머지", f"{link} 대상: release/1.0. main에 머지한 수정의 백포트입니다.", main),
            ("PR #71 머지 (squash 금지)", link, "PR #71을 squash 머지할까요?"),
            ("PR #71 머지 충돌 해결", link, plain),
        ):
            with self.subTest(title=title, body=body):
                self.assertFalse(self.registered(f"decisions#12\n{question}", self.issue(title=title, body=body)))

    def test_same_words(self):
        for question, expected in (
            ("쿠폰을 한 주문에 한 장만 쓰게 해도 될까요?", True),
            ("켜도 될까요?", False),
            ("품절 상품을 목록에서 숨겨도 될까요?", False),
            ("남은 상품 수를 목록에 보여 줘도 될까요?", False),
        ):
            with self.subTest(question):
                self.assertEqual(self.registered(f"decisions#13\n- {question}", self.QUESTIONS), expected)
        # One Korean word does not make a short English sentence say more.
        mixed = {**self.QUESTIONS, "body": "Should I deploy 앱 now?"}
        self.assertFalse(self.registered("decisions#13\nShould I deploy 앱 now?", mixed))
        ask = "쿠폰을 한 주문에 한 장만 쓰게 해도 될까요?"
        for asked, expected in (
            (f"{ask}\r\n", True),
            (f"시험이 끝나면:\n{ask}", False),
            (f"- {ask}\n- 시험이 끝났을 때만.", False),
            (f"- {ask}\n- 시험이 끝났을 때만?", False),
            (f"- {ask}\n- 시험이 끝나면 바로 켜도 될까요?", True),
            (f"  > {ask}", False),
        ):
            with self.subTest(asked=asked):
                condition = {**self.QUESTIONS, "body": f"### 결정할 질문\n\n{asked}"}
                self.assertEqual(self.registered(f"decisions#13\n{ask}", condition), expected)

    def test_link_to_a_related_pull_request(self):
        ask = "지금 변경 사항을 main 브랜치에 머지할까요?"
        pull = "https://github.com/shop/app/pull/{}".format
        issue = self.issue(title=ask, body=f"### 승인할 실행\n\n{pull(71)}\n\n### 관련 이슈·PR\n\n{pull(72)}")
        for number, expected in ((71, True), (72, False)):
            with self.subTest(number=number):
                self.assertEqual(self.registered(f"decisions#12\n{pull(number)}\n{ask}", issue), expected)

    def test_link_to_one_comment_or_commit(self):
        ask = "이 리뷰 댓글에서 제안한 변경을 지금 적용할까요?"
        pull = "https://github.com/shop/app/pull/71"
        issue = self.issue(title=ask, body=f"### 승인할 실행\n\n{pull}#discussion_r108")
        for link, expected in ((pull, True), (f"{pull}#discussion_r109", False), (f"{pull}/commits/4d5e6f7", False)):
            with self.subTest(link=link):
                self.assertEqual(self.registered(f"decisions#12\n{link}\n{ask}", issue), expected)

    def test_only_open_needs_human_covers(self):
        message = f"decisions#12\n{self.ASK}"
        for fields in ({"state": "closed", "status": "decided"}, {"status": "open"}, {"status": "discussing"}):
            with self.subTest(fields):
                self.assertFalse(self.registered(message, self.issue(**fields)))

    def test_pointer_needs_every_issue_waiting(self):
        message = "decisions#12, decisions#13에서 답해 주세요."
        self.assertTrue(self.registered(message, self.issue(12), self.issue(13)))
        self.assertFalse(self.registered(message, self.issue(12), self.issue(13, status="open")))

    def test_question_and_issue_in_different_languages(self):
        """The language of the session and the language of the issue need not be the same. The question itself has to be the same."""
        english = self.issue(title="Shall I merge the cart limit PR #71 into main?")
        self.assertTrue(self.registered("decisions#12에서 답해 주세요.", english))
        self.assertTrue(self.registered("검증을 마쳤습니다.\n\ndecisions#12\nShall I merge the cart limit PR #71 into main?", english))
        self.assertFalse(self.registered(f"decisions#12\n{self.ASK}", english))


class RequestingAgentTest(DecisionCase):
    """The agent that asked, read from an issue that was opened with the Korean form."""

    def test_form(self):
        self.baseline()
        form = "### 요청한 에이전트\n\n{}\n\n### 배경\n\n없음"
        self.respond(self.LIST, [self.decided_as(1, OPERATOR, issue_agent=None, body=form.format("shop:testbot:api"))])
        self.assertEqual(self.check(0)["pending"][0]["forward_to"], "shop:testbot:api")
        crlf = form.format("shop:testbot:api").replace("\n", "\r\n")
        self.respond(self.LIST, [self.decided_as(3, OPERATOR, issue_agent=None, body=crlf)])
        self.assertEqual(self.check(0)["pending"][0]["forward_to"], "shop:testbot:api")
        self.respond(self.LIST, [self.decided_as(2, OPERATOR, issue_agent=None, body=form.format("오너"))])
        self.assertEqual(self.check(10)["pending"], [])
        self.assertIn("there is no agent to send it to", self.claim("2", code=10))


class EarlierNoticeTest(WatchCase):
    """A notice to the owner that an earlier version worded in Korean is still confirmed, because the state keeps the text that was used."""

    def test_text_of_the_earlier_version(self):
        mention = "[질문](https://example.invalid/1#issuecomment-10) `shop:testbot:main`"
        key = "10 shop:testbot:main"
        entry = {"issue": 1, "stage": "notifying", "at": ago(minutes=30), "note": "", "mention": mention, "told": {mention: ago(minutes=30)}}
        for message, stage in ((f"- {mention}가 두 번 물었는데 답하지 않았습니다.", "escalated"), ("- 질문에 답이 없습니다.", "notifying")):
            with self.subTest(stage):
                self.write("question/state.json", {"failures": 0, "forwards": {key: entry}})
                output = {"content": message, "capturedAt": int(time.time() * 1000), "truncated": False}
                runs = self.base / "runs.json"
                runs.write_text(json.dumps({"result": {"runs": [{"status": "completed", "outputSnapshot": output}]}}), encoding="utf-8")
                self.assert_code(0, self.run_script("nh_question_watch.py", "confirm", str(runs)))
                self.assertEqual(self.read("question/state.json")["forwards"][key]["stage"], stage)


if __name__ == "__main__":
    unittest.main()
