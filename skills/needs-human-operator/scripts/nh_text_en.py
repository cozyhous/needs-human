"""The English phrases that the watch scripts read. nh_text_ko.py has the Korean ones under the same names.

A phrase that is missing here only wakes the operator bot once more. A phrase that accepts too much hides a question from the owner. So a pattern
always describes a whole sentence, and every pattern has tests for sentences that it must not accept.

REQUESTED_BY    title of the form field with the agent that asked (templates/instance/issue-forms)
REQUESTED_BY_OWNER  what that field says when the owner asks
ISSUE_WORD      the word "issue" next to a number in the text of a link
QUESTION_FIELD  titles of the form fields with the question or action to decide on (templates/instance/issue-forms)
CONDITION_ONLY  a line with a question mark that only adds a condition to the question next to it ("Only if the smoke test fails?")
POINTER         asks to answer in an issue, or says that the answer is awaited there
NOTICE          says that an approval or decision was registered in an issue
REPORT          says that checks, a review or an implementation are finished. Every word has to be in this list, because a sentence about finished
                work may also wait for the owner ("The login page is open.")
LABEL           what may stand next to a link to an issue or pull request
LETTER          a letter of the language. The language with the most letters in a sentence decides which length counts
VERBATIM_CHARS  length from which a sentence says enough to be recognized by comparing it with the text of the issue
"""

import re

from nh_text import REF

REQUESTED_BY = re.compile("Requested by")
REQUESTED_BY_OWNER = "owner"
QUESTION_FIELD = re.compile("Question to decide|Action to approve")
ISSUE_WORD = "issue"

_AND = r"(?:\s*,\s*and\s+|\s*,\s*|\s+and\s+)"
CONDITION_ONLY = re.compile(r"^(?:(?:but|and|or)\s+)?(?:only|if|when|once|after|before|unless|until|provided|assuming|except|not)\b(?!.*,\s)", re.IGNORECASE)
_PLACE = rf"(?:in|on)\s+(?:issues?\s+)?{REF}(?:{_AND}{REF})*"
POINTER = re.compile(
    r"(?:(?:(?:I\s+am|I['’]m|we\s+are|we['’]re)\s+)?waiting\s+for\s+(?:your|the|an)\s+(?:answer|reply|decision|approval)"
    r"|please\s+(?:answer|reply|decide|approve|choose|(?:leave|write)\s+your\s+(?:answer|reply|decision)))"
    rf"\s+{_PLACE}[.]*",
    re.IGNORECASE,
)
_REQUEST = r"(?:the\s+)?(?:merge\s+)?(?:approval|decision)(?:\s+request)?"
NOTICE = re.compile(
    rf"(?:{_REQUEST}\s+(?:is|was|has\s+been)\s+(?:registered|posted|recorded)"
    rf"|(?:I\s+(?:have\s+)?)?(?:registered|posted|recorded)(?:\s+{_REQUEST})?)\s+(?:in|on|as)\s+{REF}[.]*",
    re.IGNORECASE,
)
_WORK = (
    r"(?:(?:all|the|full|unit)\s+)*"
    r"(?:checks?|CI|tests?|builds?|verification|reviews?|(?:review\s+)?findings|implementation|fix(?:es)?|changes?|documentation|docs)"
)
REPORT = re.compile(
    rf"(?:{_WORK}(?:{_AND}{_WORK})*\s+(?:(?:is|are|was|were|has|have)\s+)?(?:(?:all|now|already)\s+)?(?:been\s+)?"
    r"(?:pass|passed|finished|done|complete|completed|addressed|applied)"
    rf"|I\s+(?:have\s+)?(?:finished|completed|addressed|applied)\s+{_WORK}(?:{_AND}{_WORK})*)[.]",
    re.IGNORECASE,
)
LABEL = re.compile(r"(?:PR|issue|link|approval|approval request|approval issue)?", re.IGNORECASE)

LETTER = re.compile(r"[A-Za-z]")
# English needs more letters than Korean for the same sentence: "May I turn it on now?" says little.
VERBATIM_CHARS = 40
