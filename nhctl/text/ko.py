"""Korean texts.

What is written here must not change: tests/korean/issue_texts.json compares it to the byte.
"""

from .texts import Texts

_RECORD_FORM = "결정: <고른 선택지 / 승인 / 거절>\n근거: ...\n적용 대상: <저장소·이슈·PR·환경>\n다시 볼 조건: <이 결정을 다시 검토할 상황>"
_RECORD_FORMAT = f"```text\n{_RECORD_FORM}\n```"

# A sentence that ends like this says that the decision is still open: "팀에서 아직 결정하지 못했습니다", "금요일에 결정하겠습니다", "승인 대기중". The words
# for "I will decide" after an option are a decision: "A로 정하겠습니다".
_UNDECIDED_SENTENCE = "|".join((
    r"(?:미결정|미결|미정|미확정|펜딩|(?:검토|고민|논의|대기|생각|펜딩) ?중)(?:인 상태)?(?:입니다|이에요|예요|이요|이다|임)?|(?:tbd|pending) ?(?:중|입니다|이에요|이요|임)\S*",
    r"(?:미결정|미정|미확정)으로 (?:남겨 ?)?[남두둘둡]\S*|(?:결론|결정)(?:은|을|이)?(?: 일단| 아직)? (?:보류|미룸|연기|아직)(?: ?중)?(?:입니다|이에요|임|합니다|함)?|결정을 미루\S*|추가 논의 필요|(?:고민|생각)해 (?:보겠|볼게)\S*|아직(?:요|이요)",
    r"(?:(?:검토|결정|결재|결과|답변|리뷰|승인) 대기(?: 상태)?|(?:(?<=중으로 )|(?<=내로 )|(?<!로 ))(?:결정|확정) (?:전|예정)|아직 승인 전|(?:결정이|검토가|결정|검토) 필요)(?:입니다|이에요|예요|임|함|합니다|해요)?|(?:아직|잘) 모르겠\S*",
    r"(?:결론|결정|확정)\S*(?: \S+)? (?:안|못) (?:함|했\S*|됨|됐\S*|났\S*|냄|냈\S*|내림|내렸\S*)|(?:결정|확정)(?:안|못)(?:함|했\S*|됨|됐\S*)|(?:안|못) ?정(?:함|했\S*)|(?:안|못) 정해졌\S*",
    r"(?:결론|결정|확정|정해진)(?:은|을|이|된 (?:것|게|건|바)(?:은|이)?|(?<=정해진) (?:것|게|건|바)(?:은|이)?)?(?: 아직)? 없(?:음|습니다|어요|네요)|(?:결정|확정)(?:은|이|된 (?:것|게)(?:은|이)?)? (?:아님|아닙니다|아니에요)",
    r"(?:결정하|결정되|결정을 내리|결론을 내리|정하|정해지|확정하|확정되)지 (?:못함|않음|(?:못했|않았)(?:음|다|습니다|어요|네요))|(?:결론이 나|아직 승인하)지 (?:못했|않았|않음|못함)\S*|아직 (?:승인|검토)(?:을|를)? ?(?:안|못) ?(?:함|했\S*)|결정할 수 없\S*|기다리(?:는 중|고 있)\S*",
    r"(?:(?<=중으로 )|(?<=내로 )|(?<!로 ))(?:결정|정|확정)(?:하겠|할게|할 것|할 예정)\S*",
    r"(?:추후|추후에|나중에|내일|모레|\S+요일에|\S+ (?:후|뒤)에?|보고|회의에서|(?:다음|이번) 주에) (?:다시 )?(?:결정|확정)(?:합니다|함| 예정(?:입니다|임)?)?",
    r"아직 (?:.* )?(?:결론|결정|정하|정해|확정)\S*(?: \S+)? (?:안|못|않|없)\S*(?: .*)?|아직 (?:.* )?(?:안|못) (?:결정|정하|정해|정했|확정)\S*(?: .*)?|(?:결론|결정)\S* 아직 (?:안|못|않|없)\S*(?: .*)?",
))

_UNDECIDED = (
    r"(?:아직 )?(?:미정|미결정|미확정|(?:검토|고민|논의) 중|(?:결정|확정) 전|(?:검토|결정|승인) 대기(?: 중)?|추후 결정|정하지 않음|결정하지 않음)(?:입니다|이다|이에요|예요|임|이고|이며|이라서?요?|인데요?|이지만)?|"
    r"(?:아직 )?(?:결정되지|확정되지|정해지지) (?:않았습니다|않았어요|않았음|않음)|"
    r"아직 (?:(?:정하지|결정하지|확정하지) (?:않았습니다|못했습니다|않았어요|못했어요|못함)|(?:못|안) (?:정했|결정했)(?:습니다|어요|음)|(?:결정이 |답이 )?없(?:습니다|어요|음))|"
    r"(?:아직 )?(?:잘 )?모르겠\S*|"
    r"아직(?:입니다|이에요)?|(?:결정|확정)(?:하지|되지|을|된 바|된 것이)? (?:못|없(?!이))\S*(?: \S+)?|"
    r"(?:추후|나중에|내일|다음에|다음 주에|(?:\S+ )?(?:검토|논의|확인)(?: 후| 뒤|한 뒤|하고)(?:에)?) (?:다시 )?(?:결정|정하|정함|논의|답하|알려)\S*"
)

TEXTS = Texts(
    name="Korean",
    relay_title="## 오너 답변 전달",
    relay_intro=(
        "오너가 {where} 답한 결정입니다. 오너의 명시적 지시를 위임받은 에이전트가 원문을 그대로 옮겨 "
        "적었고, 오너 계정의 결정 기록과 같은 효력을 갖습니다."
    ),
    relay_in_comment="{repository} 댓글로",
    relay_elsewhere="GitHub 밖에서 직접",
    relay_quote_title="**오너 원문**",
    table_head="| 항목 | 내용 |",
    relay_fields={
        "source": "받은 곳",
        "at": "시각",
        "decision": "결정",
        "outcome": "처리",
        "reason": "근거",
        "applies_to": "적용 대상",
        "revisit": "다시 볼 조건",
        "action": "에이전트 조치",
        "comment": "오너 댓글",
        "replaces": "고친 기록",
    },
    close_reason="닫기 사유 {reason}",
    comment_item="댓글 {id}",
    edited_comment="고친 댓글",
    record_item="기록 {id}",
    relay_source="{issue} 오너 댓글",
    withdraw_title="## 거둬들임",
    withdraw_intro="오너에게 판단을 요청하기 전에 등록한 쪽이 거둬들였습니다. 오너가 판단한 결정이 아닙니다.",
    withdraw_duplicate="중복 대상",
    withdraw_reason="사유",
    forwarded="{agent}에 전달했습니다",
    reason_line="사유: {reason}",
    labels_changed="라벨을 바꿨습니다.",
    no_value="(없음)",
    issue_edited="이슈를 고쳤습니다.",
    title_edited="- 제목: {old} → {new}",
    body_edited="- 본문: 내용을 고쳤습니다. 머리말과 관계 기록은 그대로입니다.",
    before_edit="고치기 전 제목과 본문",
    old_title="제목: {title}",
    old_body="본문(머리말 제외):",
    request_accepted="작업 요청을 받았습니다. 프로젝트 규칙대로 진행하고, 만든 PR 과 결과를 이 이슈에 남깁니다.",
    request_routed="작업 요청을 {receiver} 에게 보냈습니다({source}).",
    routed_reason="고른 이유: {reason}",
    routed_next="받은 에이전트는 `nhctl request accept` 로 받고, 진행·질문·결과를 이 이슈에 남깁니다.",
    receiver_sources={
        "chosen": "운영 봇이 고름",
        "coordinator": "프로젝트 조율 세션",
        "routed": "운영 봇의 전달 기록",
        "registered": "등록할 때 정함",
        "form": "양식의 받을 에이전트",
    },
    relation_added="관계 추가(차단하지 않음): {issues}",
    relation_removed="관계 삭제: {issues}",
    decision_requested_mention="@{owner} 판단을 요청합니다.",
    decision_requested="판단을 요청합니다.",
    trial_title="시험: 답변이 에이전트에게 전달되는지 확인 ({mark})",
    trial_body=(
        "새로 설치한 needs-human 을 확인하는 시험용 결정입니다(진행 상황: `nhctl setup status trial`). 이 답에 따라 바뀌는 것은 없습니다.\n\n"
        "**선택지**\n\n- A: \"파랑\"으로 진행\n- B: \"초록\"으로 진행\n\n"
        "**답하는 방법:** 이 이슈에 평소 말투로 댓글을 남겨 주세요. 예: \"A로 해 주세요\". 이슈를 직접 닫거나 보드에서 카드를 옮기지 마세요. "
        "운영 봇이 답을 기록하고, 이슈를 닫고, 에이전트에게 알립니다.\n\n"
        "**답을 전달받은 에이전트에게:** 실행할 일은 없습니다. 어느 선택지로 정해졌는지만 세션에서 말해 주세요.\n\n시험 표시: `{mark}`"
    ),
    review_requested="검토를 요청합니다.",
    record_form=_RECORD_FORM,
    record_request_after_move=(
        "보드에서 Decided 로 옮긴 것을 라벨에 반영했습니다. 오너의 결정 기록 댓글이 없어 이슈는 닫지 않았습니다.\n"
        "아래 형식으로 결정 기록을 남겨 주세요. 기록이 생기면 다음 동기화 때 이슈를 닫습니다.\n\n" + _RECORD_FORMAT
    ),
    record_request_after_close=(
        "completed 로 닫혀 상태를 Decided 로 반영했습니다. 오너의 결정 기록 댓글이 없습니다.\n"
        "아래 형식으로 결정 기록을 남겨 주세요(docs/design.md \"결정 기록\").\n\n" + _RECORD_FORMAT
    ),
    close_request=(
        "보드에서 Resolved 로 옮긴 것을 확인했습니다. 보드 이동만으로는 닫기 사유를 알 수 없어 "
        "이슈를 닫지 않았고 상태 라벨도 그대로 두었습니다.\n"
        "이슈를 직접 닫으면서 사유(not planned 또는 duplicate)를 골라 주세요. 닫으면 다음 동기화 때 Resolved 로 반영합니다."
    ),
    closed_without_owner=(
        "{problem}. Decision·Approval 은 오너가 닫거나, 오너가 직접 답한 결정을 "
        "`nhctl decision relay` 로 전달 기록을 남겨 닫습니다. 상태 라벨을 반영하지 않았습니다. "
        "오너가 확인해 주세요."
    ),
    closed_by_other="오너가 아닌 계정({account})이 닫은 {kind} 입니다",
    closed_by_app="오너가 아닌 계정({account})이 오너 답변 전달 기록 없이 닫은 {kind} 입니다",
    unknown_account="알 수 없음",
    decided_refused=(
        "Decided 는 Decision·Approval 에만 씁니다. 보드 Status 를 라벨 값으로 되돌렸습니다. "
        "합의·검토가 끝났으면 Resolved 로 옮겨 주세요."
    ),
    request_status_refused="{status} 는 작업 요청(Request)에만 씁니다. 보드 Status 를 라벨 값으로 되돌렸습니다.",
    conflict="라벨과 보드가 함께 바뀌어 라벨 값으로 보드를 되돌렸습니다(라벨이 기준입니다).",
    conflict_line="- {field}: 보드 {board} → 라벨 {label}",
    empty_value="(비어 있음)",
    form_project="프로젝트",
    form_priority="우선순위",
    form_blocking="Blocking",
    form_blocking_yes="막음",
    form_blocking_no="막지 않음",
    form_receiver="받을 에이전트",
    conclusion_line="합의:",
    request_fields="할 일, 배경, 완료 기준, 범위와 제외, 관련 이슈·PR, 제안 우선순위",
    form_requested_by="요청한 에이전트",
    form_requested_by_owner="오너",
    merge_title="머지",
    waiting_line="답은 {issue} 에서 기다립니다.",
    merge_word="(?<!나)머지(?!않)",
    approval_word="승인|ready",
    merge_gap=r"""(?:[\s:(`'"*을를의은는과와및·-]|번|대상|먼저|바로|승인|요청|전환|ready|PR)*""",
    other_object="이슈|계정|고객|논의|단계|댓글|사용자|안건|작업 ?요청|주문|질문|항목",
    number_joint=r"\s*(?:[과와및·]|하고)\s*",
    number_list=r"\s*(?:[과와및·]|하고)\s*",
    greeting=r"음|(?:감사|고맙|미안|안녕|죄송|확인했)\S*(?: \S+)?",
    undecided_words=_UNDECIDED,
    undecided_sentence=rf"(?:.* )?(?:{_UNDECIDED_SENTENCE})",
    # A part with a subject of its own says that only a detail is open: "A안, 일정은 미정"
    undecided_text="(?!)",
    undecided_state=rf"(?!(?:\S+ )*?(?!(?:결론|결정|승인|아직|지금|현재)[은는] )\S+[은는] )(?:.* )?(?:{_UNDECIDED_SENTENCE})",
    undecided_part=rf"{_UNDECIDED}|(?:(?:아직은|아직|일단|지금은|현재|현재로서는) )?(?:{_UNDECIDED_SENTENCE})|(?:아직 )?(?:미정|미결정|미확정|(?:결정|확정) 전|(?:결정|확정) (?:안|못) (?:함|했음|했습니다|했어요))(?:입니다|이에요|임)?",
    question_words=r"까요|할지|주세요|알려 ?주|확인해 ?주|정해 ?주|괜찮을|어떨|원하시|부탁드|되나요|바랍니다|(?:결정|승인|판단)이 필요",
)
