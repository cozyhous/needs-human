"""Korean phrases that nhctl reads. It reads them whatever the setting `language` is: an owner may write in another language
than the instance, and an issue may be older than the setting."""

from __future__ import annotations

import functools
import re
import unittest

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, commands, config, refs
from nhctl.errors import PolicyError
from nhctl.text import LANGUAGES

from tests.helpers import BOARD_OPTIONS, BOT, OWNER, FakeRest, board_item, labels_for, language, make_comment, make_context, make_issue
from tests.test_pr_link import LINKED, URL, refused
from tests.test_relay import T0, RelayCase
from tests.test_sync import FULL, planner, snapshot
from tests.test_text import assert_same_request

RECORD = "결정: B 안\n근거: 비용이 적다\n적용 대상: example-org/app#10\n다시 볼 조건: 트래픽 10배"
RELAY = """<!-- needs-human:v1 decision-relay -->
Agent    app:claude:main
Ref      example-inbox#1

---

## 오너 답변 전달

오너가 example-inbox 댓글로 답한 결정입니다.

**오너 원문**

> B 로 가자.
>
> 결정: B 로 해

| 항목 | 내용 |
| --- | --- |
| 받은 곳 | example-inbox#1 오너 댓글 |
| 시각 | 2025-06-28T01:00:00Z |
| 결정 | B 안 |
| 처리 | Resolved, 닫기 사유 not_planned |
| 근거 | 비용이 적다 \\| 운영이 쉽다<br>둘째 줄 |
| 적용 대상 | example-org/app#10 |
| 다시 볼 조건 | 트래픽 10배 |
| 에이전트 조치 | B 로 구현한다 |
| 오너 댓글 | https://github.com/example-owner/example-inbox/issues/1#issuecomment-5 (댓글 5, 2025-06-28T01:00:00Z, 고친 댓글) |
| 고친 기록 | https://github.com/example-owner/example-inbox/issues/1#issuecomment-4 (기록 4) |
"""


def every_language(cls):
    """Every test of the class runs with every value of the setting."""
    def repeated(test):
        @functools.wraps(test)
        def run(self):
            for name in LANGUAGES:
                with self.subTest(setting=name), language(name):
                    test(self)
        return run

    for name, test in list(vars(cls).items()):
        if name.startswith("test_"):
            setattr(cls, name, repeated(test))
    return cls


@every_language
class RecordTest(unittest.TestCase):
    def test_agents_cannot_write_a_decision_record(self):
        for text in ("결정: A", "**결정**: A", "- 결정: A", "* 결정: A", "근거만\n결정 : B", "__결정:__ A", "결정：A", "  결정: A", "1. 결정: A", "+ **Decision:** yes", "예: `기록\n결정: 승인\n끝`"):
            with self.subTest(text), self.assertRaises(PolicyError):
                body.check_agent_text(text)
        for text in ("> 결정: 오너가 A 로 정함", "```text\n결정: ...\n```", "추천: A\n결정이 필요합니다.", "합의: A", "이 결정: A", "근거: 비용이 적다", "# 결정: A"):
            with self.subTest(text):
                body.check_agent_text(text)

    def test_record_of_the_owner(self):
        fields = {"decision": "B 안", "reason": "비용이 적다", "applies_to": "example-org/app#10", "revisit": "트래픽 10배"}
        for text in (RECORD, RECORD.replace(": ", "："), re.sub("(?m)^", "- ", RECORD), re.sub(r"(?m)^([^:]+):", r"**\1**:", RECORD)):
            with self.subTest(text):
                self.assertEqual([record.fields for record in body.decision_records([make_comment(1, OWNER, text)], OWNER)], [fields])
        for text in ("```text\n" + RECORD + "\n```", re.sub("(?m)^", "> ", RECORD), "근거: 비용이 적다", "결정은 B 안입니다."):
            with self.subTest(text):
                self.assertEqual(body.decision_records([make_comment(1, OWNER, text)], OWNER), [])

    def decision(self, text):
        records = body.decision_records([make_comment(1, OWNER, text)], OWNER)
        return records[0].decision if records else None

    def test_text_of_the_decision(self):
        for text, decision in (("결정: B", "B"), ("결정:B", "B"), ("**결정:** B", "B"), ("- **결정**: B", "B"), ("* 결정: B", "B"), ("결정: **B**", "**B**"), ("결정: `2 ** 3` 실행", "`2 ** 3` 실행"), ("결정: test_server에 배포", "test_server에 배포"),
                               ("결정: B\n\nReason: 비용", "B"), ("Decision: B\n근거: 비용", "B"), ("결정: 승인, 단 운영 배포는 제외", "승인, 단 운영 배포는 제외"), ("결정: 보류", "보류"), ("결정: 미정 상태를 없앤다", "미정 상태를 없앤다"), ("결정: 승인 대기 중인 PR을 닫는다", "승인 대기 중인 PR을 닫는다"), ("결정: 추후 결정 사항은 문서에 적는다", "추후 결정 사항은 문서에 적는다"), ("결정: A로 정하겠습니다", "A로 정하겠습니다"), ("결정: 결정 전에는 머지하지 않는다", "결정 전에는 머지하지 않는다"), ("결정: 배포에는 오너 승인이 필요합니다", "배포에는 오너 승인이 필요합니다"), ("결정: 승인 대기 건부터 처리", "승인 대기 건부터 처리"), ("결정: A로 결정 예정", "A로 결정 예정"), ("결정: 검토 필요 없음", "검토 필요 없음"), ("결정: 결과를 기다리지 않고 배포", "결과를 기다리지 않고 배포"), ("결정: 이번 주에는 배포하지 않습니다", "이번 주에는 배포하지 않습니다"), ("결정: 아직 배포하지 않고 A로 결정", "아직 배포하지 않고 A로 결정"), ("결정: 결정 기록은 남기지 않습니다", "결정 기록은 남기지 않습니다"), ("결정: 승인, 배포일은 미정", "승인, 배포일은 미정"), ("결정: 나중에 정리한다", "나중에 정리한다"), ("결정: 검토 중인 PR을 먼저 머지", "검토 중인 PR을 먼저 머지"),
                               ("결정: B\n근거: ...\n적용 대상: <저장소·이슈·PR·환경>\n다시 볼 조건: <이 결정을 다시 검토할 상황>", "B")):
            with self.subTest(text):
                self.assertEqual(self.decision(text), decision)

    def test_comment_with_anything_else(self):
        """A comment is a record only when it holds nothing else. The operator bot reads any other comment."""
        for text in ("결정: 승인\n단, 운영 배포는 제외", "결정: 승인\n\n운영 배포는 빼 주세요.", "확인했습니다.\n\n결정: 승인", "결정:\nB", "결정: B\n---", "결정: 승인\n===", "    결정: A", "1. 결정: B", "+ 결정: B", "**결정: B**", "__결정:__ B", "> 결정: B", "~~~\n```\n결정: A\n~~~", "<!-- 이전\n결정: A\n-->",
                     "예: `기록\n결정: 승인\n끝`", "예: <code>\n결정: 승인\n</code>", "근거: ``예시\n결정: 승인\n적용 대상: 끝``", "<blockquote>\n결정: 승인\n</blockquote>", "<a title=\"예\n결정: 승인\n\" href=\"https://example.com\">링크</a>", "이 결정: A", "결정은 B 안입니다."):
            with self.subTest(text):
                self.assertIsNone(self.decision(text))

    def test_open_decision_behind_a_mark(self):
        for subject in ("PR #12", "배포", "릴리스 1.3", "머지", "승인", "A안"):
            for state in ("미정", "검토 후 결정", "금요일에 결정 예정", "승인 대기 중", "검토 중입니다", "리뷰 대기", "아직 결정하지 못했습니다", "팀장이 결정 예정", "결정은 아직 못 했습니다", "법무 검토 필요"):
                for mark in (": ", " - ", " – ", "—", "："):
                    with self.subTest(subject=subject, mark=mark, state=state):
                        self.assertIsNone(self.decision(f"결정: {subject}{mark}{state}"))
        for text in ("PR #12 (승인 대기 중)", "A안, 검토 후 결정", "PR #12 (리뷰 대기)", "네, 아직 결정이 안 났습니다", "죄송합니다, 리전은 아직 미정입니다", "감사합니다. 배포일은 아직 못정했어요", "정해진 것 없음", "정해진 게 아직 없어요", "결정은 보류입니다", "결정은 아직 보류입니다", "결정 보류 중", "일단 미정으로 두겠습니다", "“npm 배포”: 검토 후 결정"):
            with self.subTest(text):
                self.assertIsNone(self.decision(f"결정: {text}"))
        # A part with a subject of its own names an open detail.
        for text in ("A안 – 일정은 미정", "승인: 배포일은 미정", "승인 (날짜 미정)", "승인: CI 통과 후 머지", "배포: 금요일 오전 10:30", "A안 – 검토 중인 PR은 닫는다", "보류: 다음 분기에 다시 봅니다", "네, 배포일은 미정입니다", "감사합니다. A안으로 진행해 주세요. 배포일은 미정입니다", "확인했습니다. 승인합니다", "보류"):
            with self.subTest(text):
                self.assertEqual(self.decision(f"결정: {text}"), text)

    def test_comment_without_a_clear_decision(self):
        example = LANGUAGES["ko"].record_form.split("\n")[0].partition(": ")[2]
        for text in ("결정:", "**결정:**", "결정:\n근거: 비용", f"결정: {example}", f"결정: {example.strip('<>')}", f"Decision: {example}", "결정: 미정", "결정: 아직 미정", "결정: 추후 결정.", "결정: **검토 중**", "결정: 아직 미정입니다.", "결정: 검토 중입니다.", "결정: 아직 결정하지 못했습니다", "결정: 아직 결정되지 않았습니다", "결정: 아직 정해지지 않았습니다.", "결정: 결정되지 않음", "결정: 미확정", "결정: 아직 못 정했습니다", "결정: 팀에서 아직 결정을 내리지 못했습니다", "결정: 아직 결론이 안 났습니다", "결정: 결정은 아직 안 했습니다", "결정: 일정은 아직 미정입니다", "결정: 결정하지 못했습니다", "결정: 확정 전입니다", "결정: 결정 안 함", "결정: 아직 못 정함", "결정: 금요일에 결정하겠습니다", "결정: 내일 회의에서 결정하겠습니다", "결정: 회의 후 결정", "결정: 머지 승인 대기", "결정: 오늘 중으로 결정하겠습니다", "결정: 이번 주 내로 결정 예정입니다", "결정: 아직 승인 안 했습니다", "결정: 아직 승인 전입니다", "결정: 결론이 나지 않았습니다", "결정: 지금은 결정할 수 없습니다", "결정: 리뷰 대기", "결정: 법무 검토 필요", "결정: 답변을 기다리는 중입니다", "결정: 배포는 아직 결정 전입니다", "결정: 1.3 배포는 결정 예정", "결정: 머지는 결정이 필요합니다", "결정: 배포 일정은 아직 모르겠습니다", "결정: 승인 대기중", "결정: 팀에서 검토 중입니다", "결정: TBD입니다", "결정: 결정된 것 없음", "결정: 네, 아직 미정입니다", "결정: 좀 더 생각해 보겠습니다", "결정: 다음 주에 결정하겠습니다", "결정: 승인 대기", "결정: 승인 대기 중", "결정: 승인 대기 중입니다.", "결정: 아직 결정이 없습니다", "결정: TBD 검토 후", "결정: 나중에 정하겠습니다", "결정: 검토 후 결정하겠습니다.", "결정: 잘 모르겠습니다", "결정: 미정 (CI 확인 뒤)", "결정: 아직 미정입니다. 내일 정하겠습니다.", "결정: 승인해도 될까요?", "결정: 승인？",
                     "결정: A\n결정: B", "결정: A\n결정: A", "Decision: accept\n결정: 거절", "결정: B\n\nDecision: B", "결정: A\n근거: x\nReason: y", "결정: ~~승인\n배포 진행~~", "결정: ~~승인~~ 다시 정함", "~~결정: 승인~~", "결정: &#160;", "결정: &lt;승인&gt;", "결정: ` `", "결정: <code>승인</code>",
                     "결정: [승인](https://example.com)", "결정: \u3164"):
            with self.subTest(text):
                self.assertIsNone(self.decision(text))

    def test_sync_closes_only_for_a_record(self):
        for texts, closed in ((["결정: 승인"], True), (["결정: 승인\n단, 운영 배포는 제외"], False), (["승인"], False), (["결정: 승인", "결정: ~~승인~~ 보류"], False), (["결정: 승인", "운영 배포는 빼 주세요"], False), (["운영 배포도 포함하나요?", "결정: 승인"], True)):
            with self.subTest(texts):
                comments = [make_comment(number, OWNER, text, created_at=f"2025-06-28T0{number}:00:00Z") for number, text in enumerate(texts, 1)]
                rest = FakeRest([make_issue(1, labels_for(status="needs-human"))], {1: comments})
                plan = planner(rest).plan(rest.issues[1], board_item(1, **{**FULL, "status": "Decided"}), snapshot(status="Needs Human"))
                self.assertEqual((plan.issue_update is not None, bool(plan.problems)), (closed, not closed))

    def test_refusal_does_not_repeat_the_text(self):
        with self.assertRaises(PolicyError) as caught:
            body.check_agent_text("결정: 비밀")
        self.assertNotRegex(str(caught.exception), "[가-힣]")

    def test_shown_fields_are_english(self):
        (record,) = body.relay_records([make_comment(9, BOT, RELAY)], BOT)
        shown = record.shown_fields()
        url = "https://github.com/example-owner/example-inbox/issues/1#issuecomment-"
        self.assertEqual({key: shown[key] for key in ("source", "outcome", "comment", "replaces")}, {
            "source": "the owner's comment in example-inbox#1", "outcome": "Resolved, closed as not_planned", "comment": f"{url}5 (comment 5, {T0}, edited)", "replaces": f"{url}4 (record 4)"})
        self.assertEqual(shown["action"], "B 로 구현한다")
        rest = FakeRest([make_issue(1, labels_for(status="resolved"), state="closed", state_reason="not_planned")], {1: [make_comment(9, BOT, RELAY)]})
        context, out, _created = make_context(rest)
        commands.decision_show(context, 1)
        self.assertIn("Outcome: Resolved, closed as not_planned", out.getvalue())
        self.assertNotRegex(out.getvalue(), "닫기 사유|오너 댓글|고친 댓글|기록 4")

    def test_relay_record(self):
        (record,) = body.relay_records([make_comment(9, BOT, RELAY)], BOT)
        self.assertEqual(record.quote, "B 로 가자.\n\n결정: B 로 해")
        self.assertEqual((record.decision, record.close_reason), ("B 안", "not_planned"))
        self.assertEqual((record.source_comment, record.replaces), ((5, T0, True), 4))
        self.assertEqual(record.fields["reason"], "비용이 적다 | 운영이 쉽다\n둘째 줄")
        self.assertEqual(set(record.fields), {"source", "at", "decision", "outcome", "reason", "applies_to", "revisit", "action", "comment", "replaces"})
        self.assertEqual(body.decision_records([make_comment(9, OWNER, RELAY)], OWNER), [])
        for old, new in (("닫기 사유 not_planned", "닫기 사유 done"), ("닫기 사유 not_planned", "not_planned"), ("**오너 원문**", "오너 원문")):
            with self.subTest(new):
                self.assertEqual(body.relay_records([make_comment(9, BOT, RELAY.replace(old, new))], BOT), [])

    def test_withdrawal(self):
        text = "<!-- needs-human:v1 withdraw -->\nAgent    app:claude:main\n\n---\n\n## 거둬들임\n\n| 항목 | 내용 |\n| --- | --- |\n| 처리 | Resolved, 닫기 사유 duplicate |\n"
        self.assertEqual(body.withdraw_reasons([make_comment(1, BOT, text)], BOT), {"duplicate"})


@every_language
class RelaySourceTest(RelayCase):
    def test_source_in_words_does_not_replace_the_id(self):
        """An answer without --comment, in the second of a comment, is refused with the options to use, whatever the source says."""
        for source in ("example-inbox#1 오너 댓글", "example-inbox#1의 댓글 5", "example-inbox#1 세션"):
            with self.subTest(source):
                rest = self.rest(self.owner(5, "A 로 해"))
                with self.assertRaisesRegex(PolicyError, "give --comment 5 --at 2025"):
                    self.relay(rest, quote="A 로 해", source=source, at=T0)
                self.assertEqual(rest.writes, [])
                self.assertTrue(self.relay(rest, comment=5)["recorded"])
                # Once it is recorded, every source leads to that record.
                for repeated in ({"comment": 5}, {"quote": "A 로 해", "source": source}):
                    self.assertFalse(self.relay(rest, **repeated)["recorded"])
                self.assertEqual(len(self.posted(rest)), 1)

    def test_earlier_record_without_the_comment(self):
        """Earlier versions of nhctl recorded a comment without its ID, with any source."""
        for source in ("example-inbox#1 오너 댓글(보드에서 Decided로 옮김)", "example-inbox#1 댓글(5)", "example-inbox#1 댓글로 받음", "오너 답변", "session app-main"):
            with self.subTest(source):
                record = "\n".join(line.replace("example-inbox#1 오너 댓글", source).replace("not_planned", "completed").replace("Resolved", "Decided")
                                   for line in RELAY.splitlines() if "issuecomment" not in line)
                rest = self.rest(self.owner(5, "B 로 가자.\n\n결정: B 로 해"), make_comment(6, BOT, record, created_at=T0))
                self.assertFalse(self.relay(rest, comment=5)["recorded"])
                self.assertEqual(self.posted(rest), [])

    def test_owner_record_on_a_closed_issue_is_the_record(self):
        rest = self.rest(self.owner(5, "결정: A 안"), state="closed", state_reason="completed", labels=labels_for(status="decided"))
        self.assertFalse(self.relay(rest, comment=5)["recorded"])

    def test_time_in_words(self):
        rest = self.rest()
        self.assertTrue(self.relay(rest, quote="거절", at="점심 직후")["recorded"])
        self.assertFalse(self.relay(rest, quote="거절", at="점심 직후")["recorded"])


@every_language
class ReferenceTest(unittest.TestCase):
    def test_number_before_a_particle(self):
        for text in ("example-inbox#3에서", "example-inbox#3의 답", "#3은", "(#3)을"):
            with self.subTest(text):
                self.assertEqual(refs.mentioned_numbers(text), {3})
        for text in ("example-inbox#3에서", "#3은"):
            with self.subTest(text):
                self.assertEqual(refs.header_numbers(text), (3,))
        self.assertEqual(refs.mentioned_numbers("이슈#8"), set())

    def test_pull_request(self):
        for text in ("PR #12 를 머지한다", "PR(#12)을 머지한다", "로그인 수정 PR example-org/app#12", "웹PR #12", "### PR #12 머지", "PR `#12` 를 본다"):
            with self.subTest(text):
                self.assertTrue(refused("로그인 수정", text))
                self.assertFalse(refused("로그인 수정", f"{text}\n\n{URL}"))
                self.assertFalse(refused("로그인 수정", f"{text}\n\n{URL} 을 머지한다"))
                self.assertFalse(refused("로그인 수정", f"{text}\n\n[PR]({URL})을 머지한다"))
                # On GitHub the particle becomes a part of the address, which then leads nowhere.
                self.assertTrue(refused("로그인 수정", f"{text}\n\n{URL}을 머지한다"))
        with self.assertRaisesRegex(PolicyError, "Put it on a line of its own, as plain text"):
            body.check_pr_link("PR #12 머지", f"대상: {URL}을 머지한다")
        for title in ("example-org/app#12 머지 승인", "app #12 머지: 로그인", "#12 로그인 수정 PR ready"):
            with self.subTest(title):
                self.assertTrue(refused(title, "본문"))
                self.assertFalse(refused(title, LINKED))
        other = "https://github.com/example-org/app/pull/99"
        for title, expected in (("example-org/app#12 머지 승인", True), ("#12 를 머지할지", True), ("app#12를머지할까요", True), ("#12번 머지", True), ("머지(app#12)", True), ("머지: `app#12`", True), ("머지 app #12", True), ("머지 승인: app#12", True), ("#12 먼저 머지", True), ("#12 ready 전환과 머지", True), ("#12번 PR 머지", True), ("app#12(로그인 수정) 머지", True), ("PR 머지: 로그인 수정(#12)", False),
                                ("로그인 수정(app, #12) 재머지", False), ("#12 로그인 수정 PR ready", False), ("#12 로그인 수정 머지", False), ("중복 이슈 #1 과 #2 를 머지", False)):
            with self.subTest(title):
                self.assertEqual(refused(title, f"이전에 머지한 PR: {other}"), expected)
        for title in ("중복 이슈 #1 과 #2 를 머지", "나머지 #12 현황", "머지않아 #12 를 다시 본다", "작업 요청 #1 과 #2 를 머지", "app#12 나머지 작업"):
            with self.subTest(title):
                self.assertFalse(refused(title, "본문"))
        for title in ("이슈 #12 수정 PR 머지", "이슈 #12 PR ready 전환", "PR 머지: 이슈 #12 로그인 수정", "고객 #3 로그인 수정 머지", "이슈 #12 머지 승인", "이슈 #12, #13 머지 승인", "이슈 #12·#13 머지 승인", "이슈 #1, #2 머지 요청", "이슈 #1 과 #2 머지해도 될까요", "단계 #2 머지", "머지 승인: 이슈 #1 과 #2 로그인 수정", "example-org/app 머지 #12", "#12PR 머지"):
            with self.subTest(title):
                self.assertTrue(refused(title, "본문"))
                self.assertFalse(refused(title, LINKED))
        for title in ("app#99와 app#12 머지", "app#12, app#99 머지 승인", "PR #12 와 PR #99", "app#12·app#99를 머지할지", "PR(#12)와 #99", "PR `#12`와 `#99`", "PR (#12), (#99) 머지"):
            for links, expected in ((URL, True), (other, True), (f"{URL} {other}", False)):
                with self.subTest(title, links=links):
                    self.assertEqual(refused(title, links), expected)
        for title, text in (("example-org/app#7 에 확인 댓글 게시", "- 대상: 이슈 example-org/app#7"), ("example-inbox#30 다음에 머지할지", "본문"), ("PR 을 나눌지", "PR을 둘로 나눈다")):
            with self.subTest(title):
                self.assertFalse(refused(title, text))


@every_language
class FormTest(unittest.TestCase):
    FORM = "### 프로젝트\n\napp\n\n### 우선순위\n\nP2\n\n### Blocking\n\n{blocking}\n\n### 받을 에이전트\n\napp:claude:api\n\n### 결정할 질문\n\n어떤 안?\n\n### 관련 이슈·PR\n\n_No response_\n"

    def test_answers_become_labels(self):
        for blocking, labels in (("막음", {"project": "app", "priority": "P2", "blocking": "Yes"}), ("막지 않음", {"project": "app", "priority": "P2"})):
            with self.subTest(blocking):
                issue = make_issue(1, ["type:decision", "status:open"], body=self.FORM.format(blocking=blocking), author=OWNER)
                plan = planner().plan(issue, board_item(1), None)
                self.assertEqual({name: new for name, (_old, new, _reason) in plan.label_changes.items()}, labels)
        self.assertIn("P2", BOARD_OPTIONS["priority"])

    def test_free_text_that_quotes_a_form(self):
        """An example in a code block, in either language, changes neither the project nor the receiving agent."""
        form = self.FORM.format(blocking="막음") + "\n```\n### Project\n\ntooling\n\n### Receiving agent\n\napp:claude:main\n\n### Priority\n\nP0\n```\n"
        plan = planner().plan(make_issue(1, ["type:decision", "status:open"], body=form, author=OWNER), board_item(1), None)
        self.assertEqual({name: new for name, (_old, new, _reason) in plan.label_changes.items()}, {"project": "app", "priority": "P2", "blocking": "Yes"})
        issue = make_issue(1, labels_for(kind="request", status="ready"), body=form, author=OWNER)
        context, _out, _created = make_context(FakeRest([issue]), agent="global:claude:operator")
        self.assertEqual(commands.request_route(context, 1).id, "app:claude:api")

    def test_receiving_agent(self):
        issue = make_issue(1, labels_for(kind="request", status="ready"), body=self.FORM.format(blocking="막음"), author=OWNER)
        context, _out, _created = make_context(FakeRest([issue]), agent="global:claude:operator")
        self.assertEqual(commands.request_route(context, 1).id, "app:claude:api")


class QuestionTest(unittest.TestCase):
    def test_default_pattern(self):
        pattern = re.compile(config.DEFAULT_QUESTION_PATTERN)
        for text in ("머지할까요", "A 로 할지 정해야 합니다", "승인해 주세요", "알려 주시면 진행합니다", "확인해주시면 됩니다", "정해 주시면 진행합니다", "이대로 괜찮을지", "이건 어떨지", "원하시는 안", "이대로 갈까?", "승인 부탁드립니다.", "계속해도 되나요", "확인 바랍니다.", "오너의 결정이 필요합니다."):
            with self.subTest(text):
                self.assertRegex(text, pattern)
        for text in ("작업을 마쳤습니다.", "답은 example-inbox#7 에서 기다립니다.", "다음 확인은 1시간 뒤입니다."):
            with self.subTest(text):
                self.assertNotRegex(text, pattern)


class RequestFormTest(unittest.TestCase):
    def test_request_without_an_operator_bot(self):
        assert_same_request(self, "ko", "운영 봇")


if __name__ == "__main__":
    unittest.main()
