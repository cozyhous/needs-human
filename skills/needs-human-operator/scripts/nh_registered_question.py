"""Decides whether the last message of an agent session contains only questions that are already needs-human issues. nh_agent_wait.py uses it.

A hidden question never reaches the owner, so a question counts as registered only when that is certain. Every sentence that asks something has to
be one of the two kinds below. If one is not, the operator bot is woken. A "covering issue" is one that the message refers to, that is open now
and that is Needs Human. Nobody can list all the ways to ask or request something, so the other sentences have to be known ones too: a link to an
issue or PR, a note that something was registered in an issue, or a note that a verification or implementation is finished ("The review is done.").
Such a note may not stand in the same paragraph as a question, because there it could be a condition. A link to a PR says what a question next to it is
about ("Shall I merge these changes?"), so it has to be the only PR that the question of the covering issue is about. A link to one comment or
commit can mean another place than the issue does, so next to a question it is not accepted at all.

1. A pointer: a fixed phrase that asks to answer in the covering issue or says that the answer is awaited there. Example: "Please answer in
   inbox#30." The name in front is the name of the issue repository. A number with another name is not an issue of this repository.
2. The same words: the sentence is the title of the covering issue, or stands alone below the form field with its question (or alone in a body
   without headings), from a minimum length on. If that field is a list of questions, each entry stands for itself. Next to other text the
   sentence could depend on a condition or be an example, so it does not count there. Text in quotes, in code, in comments or struck out does not count either.

A question in other words is reported, also when the issue seems to ask the same. "Shall I merge PR #12?" is not covered by an Approval with the title
"Merge PR #12", because that Approval may be about another branch, a trial or a later time, and no list of words finds all of these. Being woken once
more costs little: the operator bot reads the issue and leaves out a question that is there. A session that follows its instructions leaves only the
pointer and does not repeat the question.

The phrases of each language are in nh_text_en.py and nh_text_ko.py.

It runs with the Python of macOS, `/usr/bin/python3 -I` (3.9): standard library only, no syntax from 3.10 or later.
"""

import re

import nh_issue_body
import nh_text_en
import nh_text_ko
from nh_text import PR, REF

_LANGUAGES = (nh_text_en, nh_text_ko)

_PR_NUMBER_RE = re.compile(r"(?:(?<![\w./-])([\w.-]+/[\w.-]+))?#(\d+)")
_REF_NUMBER_RE = re.compile(r"⟦(\d+)⟧")
_PARAGRAPH_RE = re.compile(r"\n\s*\n")
_SENTENCE_RE = re.compile(r"\n+|(?<=[.?!。])[*`]*\s+")
_LINK_RE = re.compile(r"\[([^\]\n]*)\]\((https?://[^)\s]+)\)")
_PR_URL_RE = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)(?:[/#][\w/#-]*)?", re.ASCII)
_LIST_MARK_RE = re.compile(r"^(?:[-*+>]|#{1,6}|\d+[.)])\s+")
_LIST_ENTRY_RE = re.compile(r"(?:[-*+]|\d+[.)])\s+")
_LIST_QUESTION_RE = re.compile(rf"{_LIST_ENTRY_RE.pattern}.*\?[*_`]*")
# A line that is something else than plain text: quoted, indented code, a table, HTML.
_NOT_PLAIN_RE = re.compile(r" {0,3}[>|<]| {4}|\t")
_CODE_RE = re.compile(r"(`+)(.+?)\1")
_EMPHASIS_RE = re.compile(r"(\*{1,3})(?=\S)([^*]+?)(?<=\S)\1")
# Emphasis around several sentences leaves its marks at the ends of the first and the last one.
_EMPHASIS_ENDS_RE = re.compile(r"^\*{1,3}(?=\w)|(?<=[.?!。)])\*{1,3}$")
# A place inside an issue or pull request, such as one comment or one commit
_PLACE_RE = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/(?:pull|issues)/\d+([/#?][\w/#?=&-]*[\w/#=&-])", re.ASCII)


class References:
    """Finds references to issues of the issue repository in a text. A bare #12 does not count, because its repository is not known."""

    def __init__(self, repository: str):
        owner, name = (re.escape(part) for part in repository.split("/", 1))
        self._url_re = re.compile(rf"https://github\.com/{owner}/{name}/issues/(\d+)(?:#[\w-]+)?")
        self._short_re = re.compile(rf"(?<![\w./-])(?:{owner}/)?{name}[\s*`]*?(?P<marks>[*`]*)#(?P<number>\d+)(?:(?P=marks))?")

    def numbers(self, text: str) -> list:
        """The numbers of the issues referred to, in the order in which they first appear."""
        return list(dict.fromkeys(int(n) for n in re.findall(r"⟦(\d+)⟧", self.mark(text))))

    def mark(self, text: str) -> str:
        """Changes references to ⟦number⟧. A link is shortened only when its text is nothing but the number of the same issue. Otherwise the text stays."""
        def shorten(part: str) -> str:
            return self._short_re.sub(r"⟦\g<number>⟧", self._url_re.sub(r"⟦\1⟧", part))

        def link(match):
            url = self._url_re.fullmatch(match.group(2))
            if not url:
                return match.group(0)
            number = url.group(1)
            label = shorten(match.group(1))
            words = (language.ISSUE_WORD for language in _LANGUAGES)
            patterns = (rf"[\s*`]*(?:{word}\s*)?(?:⟦{number}⟧|#{number})?(?:\s*{word})?[\s*`]*" for word in words)
            same = any(re.fullmatch(pattern, label, re.IGNORECASE) for pattern in patterns)
            return f"⟦{number}⟧" if same else match.group(0)

        return shorten(_LINK_RE.sub(link, text))


def is_open_question(issue: dict) -> bool:
    """Whether the issue is open and waits for the owner's decision."""
    return issue["state"] == "open" and issue["status"] == "needs-human"


def all_registered(message: str, issues: list, question: "re.Pattern[str]", references: References) -> bool:
    """Whether every sentence of the message that asks something is in a covering issue among issues (the ones it refers to)."""
    covering = [issue for issue in issues if is_open_question(issue)]
    if not covering:
        return False
    found = False
    all_sentences = [(sentence, _plain(references.mark(sentence))) for sentence in sentences(message)]
    asking = [issue for issue in covering if any(_is_verbatim(sentence, plain, [issue], references) for sentence, plain in all_sentences)]
    for paragraph in _PARAGRAPH_RE.split(message):
        asked = reported = False
        for sentence in sentences(paragraph):
            plain = _plain(references.mark(sentence))
            if _registered(sentence, plain, covering, references):
                asked = True
                found = found or bool(question.search(sentence))
            elif _is_reference(plain, covering, asking) and not (asking and _PLACE_RE.search(sentence)):
                continue
            elif _match("REPORT", plain) and not question.search(sentence):
                reported = True
            else:
                return False
        if asked and reported:
            return False
    return found


def sentences(text: str) -> list:
    return [s.strip() for s in _SENTENCE_RE.split(text) if s and s.strip()]


def _registered(sentence: str, plain: str, covering: list, references: References) -> bool:
    return _is_pointer(plain, covering) or _is_verbatim(sentence, plain, covering, references)


def _match(name: str, sentence: str):
    """The match of the whole sentence with this pattern of one language. None if no language matches."""
    return next(filter(None, (getattr(language, name).fullmatch(sentence) for language in _LANGUAGES)), None)


def _is_reference(sentence: str, covering: list, asking: list) -> bool:
    """Whether it is only a link to a covering issue or to a PR that this issue names, or a note that something was registered in that issue.
    asking has the issues whose question stands in the message."""
    if not {int(n) for n in _REF_NUMBER_RE.findall(sentence)} <= {issue["number"] for issue in covering}:
        return False
    if _match("NOTICE", sentence):
        return True
    prs = _PR_NUMBER_RE.findall(sentence)
    if asking:
        named = all(_is_about(issue, repository, number) for issue in asking for repository, number in prs)
    else:
        named = all(any(_names_pull(_text(issue), repository, number) for issue in covering) for repository, number in prs)
    if not named:
        return False
    label = re.sub(r"[\s():,./\[\]·|-]+", " ", re.sub(rf"{REF}|{PR}", " ", sentence)).strip()
    return bool(_match("LABEL", label)) and bool(prs or _REF_NUMBER_RE.search(sentence))


def _is_about(issue: dict, repository: str, number: str) -> bool:
    """Whether the question of the issue is about this PR and no other. A PR that the issue names elsewhere, such as a related one, does not count."""
    text = "\n".join([issue["title"], *_question_fields(issue["body"])])
    pulls = {found for _name, found in _pulls(text)}
    return pulls == {number} and len({name for name, _found in _pulls(text)} - {""}) <= 1 and _names_pull(text, repository, number)


def _names_pull(text: str, repository: str, number: str) -> bool:
    """Whether the text names this PR. A number without a repository is not enough when the text has it for two repositories."""
    named = {name for name, found in _pulls(text) if found == number}
    return repository.lower() in named if repository else bool(named) and len(named - {""}) <= 1


def _pulls(text: str) -> list:
    """(repository or "", number) of each PR in the text."""
    return [(name.lower(), number) for name, number in _PR_NUMBER_RE.findall(_PR_URL_RE.sub(r" PR \1#\2", text))]


def _text(issue: dict) -> str:
    return f"{issue['title']}\n{nh_issue_body.shown(issue['body'])}"


def _is_pointer(sentence: str, covering: list) -> bool:
    if not _match("POINTER", sentence):
        return False
    return {int(n) for n in _REF_NUMBER_RE.findall(sentence)} <= {issue["number"] for issue in covering}


def _is_verbatim(sentence: str, plain: str, covering: list, references: References) -> bool:
    language = max(_LANGUAGES, key=lambda module: len(module.LETTER.findall(plain)))
    if not language.LETTER.search(plain) or len(plain) < language.VERBATIM_CHARS:
        return False
    # The short form of a link does not tell which comment or commit it points to.
    places = _PLACE_RE.findall(sentence)
    return any(plain == _plain(references.mark(asked)) and places == _PLACE_RE.findall(asked)
               for issue in covering for asked in [issue["title"], *_asked(issue["body"])])


def _asked(body: str) -> list:
    """The sentences of the body that ask the question of the issue by themselves, without any text next to them."""
    fields = _question_fields(body)
    if len(fields) != 1:
        return []
    # An entry that was struck out as a whole leaves only its list mark.
    lines = [line.rstrip() for line in fields[0].splitlines() if _LIST_ENTRY_RE.sub("", line.strip() + " ").strip()]
    if len(lines) != 1 and not all(_LIST_QUESTION_RE.fullmatch(line) for line in lines):
        return []
    if any(language.CONDITION_ONLY.search(_plain(line)) for language in _LANGUAGES for line in lines):
        return []
    if any(_NOT_PLAIN_RE.match(line) or "```" in line or _CODE_RE.fullmatch(_LIST_ENTRY_RE.sub("", line.strip(), count=1)) for line in lines):
        return []
    return [line for line in lines if len(sentences(line)) == 1]


def _question_fields(body: str) -> list:
    """The text below each form field with the question of the issue. A body without headings is one such text."""
    if not nh_issue_body.has_headings(body):
        return [nh_issue_body.shown(body)]
    return [text for language in _LANGUAGES for text in nh_issue_body.fields(body, language.QUESTION_FIELD)]


def _plain(sentence: str) -> str:
    """The text to compare: without list marks and emphasis, and with URLs of PRs shortened to "PR repository#number". What is in code stays as it is."""
    codes = []

    def keep(match) -> str:
        codes.append(match.group(2))
        return f"\0{len(codes) - 1}\0"

    text = _LINK_RE.sub(_plain_link, sentence)
    text = _PR_URL_RE.sub(r"PR \1#\2", text)
    text = _LIST_MARK_RE.sub("", text.strip())
    text = _EMPHASIS_ENDS_RE.sub("", _EMPHASIS_RE.sub(r"\2", _CODE_RE.sub(keep, text)))
    return re.sub("\0(\\d+)\0", lambda match: codes[int(match.group(1))], " ".join(text.split()))


def _plain_link(match) -> str:
    """Shortens the link of a PR to its URL. The text and the target of any other link both stay, and so do those of a PR whose text says something else."""
    label, url = match.groups()
    pull = _PR_URL_RE.fullmatch(url)
    if pull:
        repository, number = pull.groups()
        same = rf"[\s*`]*(?:PR\s*)?(?:{re.escape(repository)})?#{number}[\s*`]*"
        return url if label.strip() == url or re.fullmatch(same, label) else f"{label} {url}"
    return f"{label} {url}"
