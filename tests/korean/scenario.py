"""Commands whose Korean results are kept in issue_texts.json.

run() plays a fixed series of nhctl commands on a fake GitHub and a fake board and returns everything they write. The file
was made with the version of nhctl that wrote only Korean. With `language: ko` the result must stay the same to the byte:
issues written by either version have to be readable by the other. The people, projects and repositories are made up.
"""

from __future__ import annotations

import ast
import io
import json
import os
import re
import types
from pathlib import Path

from nhctl import body, cli
from nhctl.registry import Agent, Project, Registry
from nhctl.text import LANGUAGES

from tests.helpers import BOT, OWNER, FakeBoard, FakeRest, make_comment, make_issue

MAIN, API, OPERATOR = "app:claude:main", "app:claude:api", "global:claude:operator"
CAPS = frozenset({"create", "comment", "edit", "accept", "triage", "resolve", "relay"})
OPERATOR_CAPS = CAPS | {"register", "sync", "route"}

HANGUL = re.compile("[\u1100-\u11ff\u3130-\u318f\uac00-\ud7a3]+")

# Characters with a meaning in Markdown tables, format strings and regular expressions, and a second line.
ODD = "표 | 와 {중괄호} {0} 와 \\1 와 %s\n둘째 줄"
RELAY = ["--source", "세션 app-main", "--at", "2025-06-20 19:00 KST", "--decision", "A 안", "--action", "A 안으로 구현"]
FULL_RELAY = [*RELAY, "--reason", ODD, "--applies-to", "example-org/app#7", "--revisit", "사용자가 늘면"]
FORM = "### 프로젝트\n\napp\n\n### 우선순위\n\nP1\n\n### Blocking\n\n막음\n\n### 받을 에이전트\n\napp:claude:api\n"
SYNC = (OPERATOR, ["board", "sync"])
RECORD = "결정: A 안\n근거: 단순함\n적용 대상: example-org/app#1\n다시 볼 조건: 사용자가 늘면"


def run() -> list:
    """[{"case": name, "writes": [...], "output": what the commands printed}, ...]"""
    before = os.environ.get("NHCTL_NO_BOARD_SYNC")
    os.environ["NHCTL_NO_BOARD_SYNC"] = "1"
    try:
        return [*_commands(), *_board_syncs()]
    finally:
        if before is None:
            del os.environ["NHCTL_NO_BOARD_SYNC"]
        else:
            os.environ["NHCTL_NO_BOARD_SYNC"] = before


def with_english_input() -> types.ModuleType:
    """This module with every Korean string in it replaced: the phrases that nhctl reads by the English ones, all others by "x"."""
    korean, english = LANGUAGES["ko"], LANGUAGES["en"]
    phrases = {korean.close_reason.format(reason=""): english.close_reason.format(reason="")}
    phrases.update({f"### {getattr(korean, name)}\n": f"### {getattr(english, name)}\n" for name in ("form_project", "form_priority", "form_receiver")})
    phrases[korean.form_blocking_yes] = english.form_blocking_yes
    phrases.update({f"{title}:": f"{english.relay_fields[key]}:" for title, key in korean.record_fields.items()})

    class Translate(ast.NodeTransformer):
        def visit_Constant(self, node: ast.Constant) -> ast.Constant:
            if isinstance(node.value, str):
                for old, new in phrases.items():
                    node.value = node.value.replace(old, new)
                node.value = HANGUL.sub("x", node.value)
            return node

    module = types.ModuleType(f"{__name__}_in_english")
    tree = Translate().visit(ast.parse(Path(__file__).read_text(encoding="utf-8")))
    exec(compile(tree, __file__, "exec"), vars(module))
    return module


def _registry() -> Registry:
    return Registry(
        [
            Project(key="app", label="project:app", board_option="app", workspaces={}, coordinator=MAIN),
            Project(key="tooling", label="project:tooling", board_option="tooling", workspaces={}, coordinator=OPERATOR),
        ],
        [
            Agent(id=MAIN, project="app", capabilities=CAPS),
            Agent(id=API, project="app", capabilities=CAPS),
            Agent(id=OPERATOR, project="global", capabilities=OPERATOR_CAPS),
        ],
    )


def _labels(kind: str, status: str, *more: str) -> list:
    return [f"type:{kind}", "project:app", f"status:{status}", "priority:P1", *more]


def _written(agent: str = MAIN, **header) -> str:
    return body.render(body.Header(agent=agent, **header), "## 배경\n본문 #3")


def _relayed(comment_id: int, quote: str, at: str, **fields) -> object:
    values = {"source": "세션 app-main", "at": at, "decision": "A 안", "action": "구현", "outcome": "Decided, 닫기 사유 completed"}
    text = body.render(body.Header(agent=MAIN, marks=(body.MARK_DECISION_RELAY,)), body.render_relay(quote, {**values, **fields}))
    return make_comment(comment_id, BOT, text, created_at="2025-06-29T00:00:00Z")


def _world() -> FakeRest:
    rest = FakeRest(
        [
            make_issue(1, _labels("decision", "open"), title="저장 방식 `A` 를 고를까요?", body=_written(related=(3,))),
            make_issue(2, _labels("decision", "needs-human"), title="둘째", body=_written()),
            make_issue(3, _labels("discussion", "discussing"), title="셋째", body=_written()),
            make_issue(4, _labels("request", "ready"), title="넷째", body=_written(OPERATOR)),
            make_issue(5, _labels("request", "ready"), title="다섯째", body=FORM, author=OWNER),
            make_issue(6, _labels("review", "open"), title="여섯째", body=_written()),
            make_issue(7, _labels("approval", "needs-human"), title="일곱째", body=_written()),
            make_issue(8, _labels("request", "ready"), title="여덟째", body=_written(OPERATOR, to=API)),
            make_issue(9, _labels("decision", "decided"), title="아홉째", body=_written(), state="closed", state_reason="completed", closed_by=BOT),
            make_issue(10, _labels("decision", "needs-human", "blocking"), title="열째", body=_written()),
        ],
        {
            2: [make_comment(50, OWNER, "A 로 갑시다.\n\n" + ODD, created_at="2025-06-28T01:00:00Z")],
            3: [make_comment(51, OWNER, "왜 그런가요?")],
            7: [make_comment(52, OWNER, "승인", created_at="2025-06-28T01:00:00Z", updated_at="2025-06-28T02:00:00Z")],
            9: [_relayed(60, "A 로 해", "2025-06-28 10:00 KST")],
            10: [make_comment(53, BOT, _written(marks=(body.MARK_DECISION_REQUEST, body.MARK_OWNER_MENTION)))],
        },
    )
    return rest


def _commands() -> list:
    cases = [
        *[
            (MAIN, ["issue", "create", "--type", kind, "--project", "app", "--priority", "P1", "--title", "제목", "--body", "본문",
                    "--related", "1,3", "--blocked-by", "2", "--blocking"])
            for kind in ("decision", "discussion", "review", "approval")
        ],
        (OPERATOR, ["issue", "create", "--type", "request", "--project", "app", "--priority", "P2", "--title", "제목", "--body", "본문", "--to", API]),
        (MAIN, ["issue", "comment", "1", "--body", ODD]),
        (MAIN, ["issue", "comment", "3", "--body", "답", "--reply-to", "51"]),
        (OPERATOR, ["issue", "comment", "3", "--reply-to", "51", "--forwarded-to", MAIN]),
        (OPERATOR, ["issue", "comment", "3", "--reply-to", "51", "--forwarded-to", MAIN, "--body", "메모와 함께"]),
        (OPERATOR, ["issue", "comment", "1", "--body", "봐 주세요", "--to", MAIN]),
        (MAIN, ["issue", "edit", "1", "--title", "새 ``제목``", "--body", "새 본문", "--reason", ODD]),
        (MAIN, ["issue", "edit", "1", "--title", "제목만", "--reason", "바뀜"]),
        (MAIN, ["issue", "edit", "1", "--body", "본문만", "--reason", "바뀜"]),
        (MAIN, ["issue", "set", "1", "--priority", "P0", "--blocking", "--body", ODD]),
        (MAIN, ["issue", "set", "10", "--no-blocking"]),
        (OPERATOR, ["issue", "set", "1", "--project", "tooling", "--body", "옮김"]),
        (MAIN, ["issue", "withdraw", "1", "--reason", ODD]),
        (MAIN, ["issue", "withdraw", "1", "--reason", "중복", "--duplicate-of", "3"]),
        (MAIN, ["issue", "relate", "1", "--related", "2,6"]),
        (MAIN, ["issue", "relate", "1", "--related", "3", "--remove"]),
        (MAIN, ["issue", "relate", "1", "--blocked-by", "2"]),
        (MAIN, ["status", "set", "1", "discussing"]),
        (MAIN, ["status", "set", "1", "needs-human", "--body", "요약"]),
        (MAIN, ["status", "set", "3", "resolved", "--body", "합의: 함"]),
        (MAIN, ["decision", "request", "1"]),
        (MAIN, ["decision", "request", "1", "--body", ODD]),
        (MAIN, ["decision", "request", "10", "--body", "다시 봐 주세요"]),
        (MAIN, ["decision", "relay", "2", "--quote", "A 로 해\n\n> 인용\n" + ODD, *FULL_RELAY]),
        (MAIN, ["decision", "relay", "2", "--quote", "그만둬", *RELAY, "--outcome", "not-planned"]),
        (MAIN, ["decision", "relay", "2", "--quote", "중복이야", *RELAY, "--outcome", "duplicate"]),
        (OPERATOR, ["decision", "relay", "2", "--comment", "50", "--at", "2025-06-28T01:00:00Z", "--decision", "A", "--action", "구현"]),
        (OPERATOR, ["decision", "relay", "7", "--comment", "52", "--at", "2025-06-28T02:00:00Z", "--decision", "승인", "--action", "머지"]),
        (OPERATOR, ["decision", "relay", "7", "--comment", "52", "--at", "2025-06-28T02:00:00Z", "--source", "오너 댓글 두 번째 버전", "--decision", "승인", "--action", "머지"]),
        (MAIN, ["decision", "relay", "9", "--quote", "A 로 해 주세요", *RELAY, "--replaces", "60"]),
        (OPERATOR, ["request", "route", "4", "--to", API, "--reason", ODD]),
        (OPERATOR, ["request", "route", "4"]),
        (OPERATOR, ["request", "route", "5"]),
        (OPERATOR, ["request", "route", "8"]),
        (API, ["request", "accept", "5", "--body", ODD]),
        (MAIN, ["request", "accept", "4"]),
        (MAIN, ["review", "request", "6", "--to", API]),
        (MAIN, ["review", "request", "6", "--to", API, "--body", "봐 주세요"]),
    ]
    results = [_play(" ".join(argv), _world(), [(agent, argv)]) for agent, argv in cases]
    # The receiver of a second message comes from the record of the first one.
    route = ["request", "route", "4"]
    results.append(_play("route again", _world(), [(OPERATOR, [*route, "--to", API]), (OPERATOR, route)]))
    return results


def _play(name: str, rest: FakeRest, commands: list, board: FakeBoard = None) -> dict:
    printed = ""
    for agent, argv in commands:
        out, err = io.StringIO(), io.StringIO()
        os.environ["NHCTL_STATE_DIR"], before = str(rest.state_dir), os.environ.get("NHCTL_STATE_DIR")
        try:
            code = cli.main(["--agent", agent, *argv], out=out, err=err, cwd=Path("/nonexistent"), registry=_registry(),
                            rest_factory=lambda: rest, board_factory=lambda: board)
        finally:
            if before is None:
                del os.environ["NHCTL_STATE_DIR"]
            else:
                os.environ["NHCTL_STATE_DIR"] = before
        if code:
            raise AssertionError(f"{name}: exit code {code}\n{err.getvalue()}")
        printed += out.getvalue() + err.getvalue()
    return {"case": name, "writes": json.loads(re.sub(r"rq-[0-9a-f]{8}", "rq-ID", json.dumps(rest.writes, ensure_ascii=False))), "output": printed}


def _board_syncs() -> list:
    """What `board sync` writes after the owner or someone else changed an issue or the board."""
    results = [_play("sync: answers of an issue form", FakeRest([make_issue(1, ["type:decision", "status:open"], title="양식", body=FORM, author=OWNER)]), [SYNC], FakeBoard())]

    def moved(name: str, kind: str, change, comments=()) -> None:
        rest, board = FakeRest([make_issue(1, _labels(kind, "needs-human" if kind != "discussion" else "discussing"), title="하나")], {1: list(comments)}), FakeBoard()
        _play(name, rest, [SYNC], board)
        rest.writes.clear()
        change(rest.issues[1], board)
        results.append(_play(f"sync: {name}", rest, [SYNC], board))

    def closed(by, reason="completed"):
        def change(issue, _board) -> None:
            issue.state, issue.state_reason, issue.closed_by = "closed", reason, by
        return change

    def both_changed(issue, board) -> None:
        issue.labels = ["type:decision", "project:app", "status:discussing", "priority:P0"]
        board.move(1, "status", None)
        board.move(1, "priority", "P3")

    moved("a decision moved to Decided", "decision", lambda _issue, board: board.move(1, "status", "Decided"))
    moved("a decision with a record moved to Decided", "decision", lambda _issue, board: board.move(1, "status", "Decided"), [make_comment(70, OWNER, RECORD)])
    moved("an approval moved to Resolved", "approval", lambda _issue, board: board.move(1, "status", "Resolved"))
    moved("a discussion moved to Decided", "discussion", lambda _issue, board: board.move(1, "status", "Decided"))
    moved("a decision moved to Ready", "decision", lambda _issue, board: board.move(1, "status", "Ready"))
    moved("a decision moved to In Progress", "decision", lambda _issue, board: board.move(1, "status", "In Progress"))
    moved("closed by the owner without a record", "decision", closed(OWNER))
    moved("canceled by the owner", "decision", closed(OWNER, "not_planned"))
    moved("closed by someone else", "decision", closed("someone"))
    moved("closed by an unknown account", "approval", closed(None))
    moved("closed by the App without a record", "approval", closed(BOT))
    moved("labels and board both changed", "decision", both_changed)
    return results
