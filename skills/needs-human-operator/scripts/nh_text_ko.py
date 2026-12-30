"""The Korean phrases that the watch scripts read. The names are explained in nh_text_en.py."""

import re

from nh_text import REF

REQUESTED_BY = re.compile("요청한 에이전트")
REQUESTED_BY_OWNER = "오너"
QUESTION_FIELD = re.compile("결정할 질문|승인할 실행")
ISSUE_WORD = "이슈"

_AND = r"\s*(?:,|와|과|및)\s*"
CONDITION_ONLY = re.compile(r"(?:만|면|때|경우|후|뒤|전)(?:에|에만|에는|만)?\s*\?")
POINTER = re.compile(
    rf"(?:(?:답|답변|결정|승인|판단)[은는을를]?\s+)?{REF}(?:{_AND}{REF})*\s*(?:이슈)?\s*에서?\s*"
    r"(?:(?:답해|답변해|답을\s+(?:남겨|적어)|결정해|판단해|승인해|정해|골라)\s?주(?:세요|시면\s+됩니다)|기다(?:립니다|리고\s+있습니다))[.]*"
)
NOTICE = re.compile(
    rf"(?:(?:머지\s+)?(?:승인|결정|판단)(?:\s+요청)?[은는을를]?\s+)?{REF}\s*에도?\s+(?:등록했|올렸|올려\s+두었|올려\s+뒀|남겼)습니다[.]*"
)
REPORT = re.compile(
    r"(?:(?:checks|CI|테스트|빌드|검증|리뷰|지적|구현|수정|변경|문서|전체|단위)(?:[을를이가은는도와과]|까지)?,?\s+)+(?:(?:모두|전부|다시|이미)\s+)?"
    r"(?:마쳤|끝났|끝냈|통과했|완료했|완료됐|반영했)습니다[.。]"
)
LABEL = re.compile(r"(?:PR|이슈|링크|승인|승인 요청|승인 이슈)?")

LETTER = re.compile(r"[가-힣]")
VERBATIM_CHARS = 15
