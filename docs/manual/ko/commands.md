<!-- Translated from docs/manual/en/commands.md, SHA-256 3ee61cf555c146b84148c682a67afe7e6c79cbe3d20a69a2478defdf01544c0e -->

# nhctl 명령

nhctl 명령이 하는 일과, 명령이 거절하는 이유를 적었습니다. 설치는 [install.md](install.md)를 따릅니다. 전체 옵션은 `nhctl <그룹> <명령> --help`로 봅니다.

nhctl은 인스턴스의 GitHub App으로 이슈, 댓글, 라벨을 읽고 씁니다. 필요한 명령을 실행할 때 macOS Keychain의 App 키로 설치 토큰을 만들고 메모리에만 둡니다. 보드는
오너의 `gh` 로그인으로 씁니다.

예시의 `app`은 프로젝트 키이고, `inbox`는 이슈 저장소의 이름입니다. nhctl의 출력과 오류는 언제나 영어이므로 이 문서에도 영어 그대로 적었습니다.

- 에이전트는 이슈 저장소에 nhctl로만 쓰고 `gh`로는 쓰지 않습니다. 다른 저장소에는 지금처럼 `gh`를 씁니다.
- 결정은 오너, 곧 질문에 답하는 사람이 합니다. 오너가 명시적으로 결정하거나 승인하면 에이전트는 그대로 따릅니다. 그것이 이슈 저장소의 Decision이나 Approval에 대한 답이면 에이전트가 `nhctl decision relay`로
  오너의 말을 인용해 기록합니다. 오너의 지시 없이 결정을 스스로 확정하지 않습니다.

| 종료 코드 | 뜻 |
| --- | --- |
| 0 | 성공. 바꿀 것이 없었을 때도 0입니다 |
| 1 | 실행하다 실패함. 연결이 안 되거나, 설정이 잘못됐거나, 없는 이슈인 경우 등입니다 |
| 2 | 명령을 잘못 씀. 모르는 옵션이 있거나, 필요한 옵션이 빠졌거나, 값의 형식이 틀렸거나 선택지에 없거나, `config get`에 없는 키를 준 경우입니다 |
| 3 | 규칙에 어긋나 거절함. 아무것도 쓰지 않았습니다 |

## Agent ID

- `--agent <Agent ID>`로 줍니다. 주지 않으면 현재 폴더가 속한 워크스페이스(`registry/projects.yaml`의 `orca.workspaces`)의 에이전트로 정합니다. `nhctl whoami`로 확인합니다. 조회만 하는 다른 명령은 에이전트가 없어도 됩니다.
- Agent ID가 필요한 명령인데 현재 폴더의 에이전트가 없거나 둘 이상이면, nhctl은 거절하고 `--agent`를 달라고 합니다. 워크스페이스 안에서는 그 워크스페이스의 에이전트만 `--agent`로 줄 수 있습니다. 운영 봇처럼
  워크스페이스가 없는 봇은 워크스페이스 밖에서 `--agent`를 씁니다.
- 에이전트는 `registry/agents.yaml`의 `permissions`에 있는 일만 할 수 있습니다. 프로젝트 에이전트는 자기 프로젝트의 이슈에만 씁니다. 다른 프로젝트의 라벨이 있는 이슈는 nhctl이 거절합니다.
  프로젝트 라벨이 없거나 Registry에 없는 라벨만 있는 이슈는 거절하지 않으므로, 어느 프로젝트의 이슈인지 먼저 확인합니다.
- 에이전트의 ID를 바꾸면 예전 ID를 `aliases`에 남깁니다. 예전 ID도 계속 동작하고, stderr에 지금 ID를 알려 줍니다. 닫힌 이슈의 머리말과 기록에 남은 예전 ID도 그대로 유효합니다.

## 이슈 번호

이슈는 `inbox#42`처럼 `<저장소 이름>#<번호>`로 적습니다. nhctl도 글의 머리말과 관련 이슈 목록에 이 형식을 씁니다. 그 밖의 메시지에 `#42`처럼 번호만 나오면 이슈 저장소의 이슈입니다.

- 명령에 번호를 줄 때는 `42`, `inbox#42`, `alice/inbox#42`를 모두 쓸 수 있습니다. `'#42'`도 되지만 따옴표가 필요합니다. 따옴표가 없으면 `#`부터 주석으로 보는 셸이 많습니다. 다른 저장소의 이름이 붙어 있으면 이 저장소에 같은 번호의 이슈가 있어도 GitHub를 조회하기 전에 거절합니다(종료 코드 1).
- 본문이나 댓글에 이름 없이 적은 `#42`는 이슈 저장소의 이슈로 봅니다. 다른 저장소에서 이슈를 옮겨 와 옛 번호와 새 번호가 헷갈릴 수 있으면 `link_bare_numbers`를 `false`로 둡니다. 그러면 nhctl이 이름이 있는 번호만
  관계와 언급으로 셉니다. GitHub 화면에서는 `#42`도 그대로 링크로 보입니다.
- 댓글 ID를 받는 옵션(`--reply-to`, `--comment`, `--replaces`)에는 숫자만 씁니다.

## 자주 쓰는 명령

이 문서의 예시에서 `#` 뒤는 설명입니다. macOS의 기본 셸인 zsh에서 명령을 직접 입력하면 이 설명도 명령의 일부로 처리됩니다. 복사할 때 설명을 빼거나, 먼저 `setopt interactivecomments`를 실행합니다.

```bash
nhctl whoami

# 등록. 유형, 프로젝트, status:open, 우선순위 라벨을 붙이고, --blocking이면 blocking도 붙인다.
# 본문 뼈대에는 이슈 양식의 글 항목만 있다. 프로젝트, 우선순위, Blocking, 받을 에이전트는 `issue create`의 옵션으로 준다.
nhctl issue template --type decision > body.md
# 이제 body.md를 채운다. 비어 있는 항목이 있어도 nhctl은 알려 주지 않는다.
nhctl issue create --type decision --project app --priority P1 --blocking \
  --title "데이터 접근 계층을 따로 둘까요?" --body-file body.md

# 조회. 관계를 빼면 다른 이슈를 읽지 않아 빠르다.
nhctl issue show 42 [--json] [--no-comments] [--no-relations]
nhctl issue list [--state open|closed|all] [--status needs-human] [--type decision] [--project app] [--limit 50] [--json]   # --limit 0이면 전부

# 댓글. --to를 주면 그 에이전트에게 보내는 요청이 되고 요청 ID가 붙는다.
nhctl issue comment 42 --body "조회가 복잡한 영역만 나누는 쪽을 제안합니다." [--reply-to <댓글 ID>] [--to app:claude:api]

# 검토 요청. nhctl은 이슈에 요청을 쓰기만 한다. 그 에이전트의 세션에는 `orca orchestration send --type handoff`(답을
# 기다리면 `--type question`)로 직접 알린다. `issue comment --to`도 마찬가지다. `--type`이 없으면 상태 메시지로 보내져 쉬고 있는 세션을
# 깨우지 않는다.
nhctl review request 42 --to app:claude:api [--body "쿼리 부분을 봐 주세요."]

# 상태: open, discussing, needs-human, resolved(Discussion, Review, 작업 요청. --body나 --body-file 필수)
# 작업 요청에만: draft와 ready(운영 봇), in-progress
nhctl status set 42 discussing
nhctl status set 43 resolved --body "합의: ..." [--close-reason completed|not-planned|duplicate]

# 오너에게 판단을 요청한다. 이슈가 Needs Human이 된다. 오너 멘션은 이슈마다 처음 한 번만 한다.
# PR에 관한 판단이면 요약에도 PR의 전체 링크를 적는다.
nhctl decision request 42 [--body "판단에 필요한 요약"]
nhctl decision show 42 [--json]

# 오너가 GitHub 밖(Orca 터미널, 채팅, 파일)에서 답했을 때: 원문을 그대로 기록하고 이슈를 Decided로 닫는다.
# Decision과 Approval에만 쓴다. --reason, --applies-to, --revisit는 선택이다.
# --at은 오너가 답한 시각이다. 시간대를 Z, UTC, KST나 +01:00 같은 오프셋으로 함께 적는다.
# 오너가 취소나 중복이라고 했으면 --outcome not-planned 또는 --outcome duplicate를 붙인다(Resolved).
nhctl decision relay 42 --quote "B로 가자. 운영 비용이 더 중요해." \
  --source "app-main 터미널" --at "2030-01-15 22:10 +01:00" \
  --decision "B안" --action "B안으로 구현한다"
# 오너가 이슈 댓글로 답했을 때: 댓글 ID를 준다. --at은 읽은 댓글의 updated_at이다.
# `issue show`에는 댓글을 쓴 시각이 나온다. 오너가 나중에 고친 댓글이면 nhctl이 거절하면서 updated_at을 알려 준다.
nhctl decision relay 42 --comment <오너의 댓글 ID> --at "2030-01-15T21:10:05Z" --decision "B안" --action "B안으로 구현한다"
# --replaces <지금 유효한 기록의 댓글 ID>: 그 기록이 틀렸을 때, 또는 nhctl이 더 이른 답이라며 거절했지만 오너가 이 답이 최종이라고
# 확인했을 때만 쓴다. 명령을 되풀이하려고 쓰지 않는다.

# 도중에 멈춘 relay의 남은 일(라벨과 닫기)을 마친다. 새로 기록하지 않는다.
# --not-written: 이슈를 열어 기록이 없는 것을 확인한 뒤에만 준다. 멈춘 상태를 지운다.
nhctl decision resume 42 [--not-written]

# 오너에게 물은 적 없는 Decision이나 Approval을 거둬들인다(등록한 에이전트나 운영 봇, 사유 필수).
# 판단을 요청했거나 Needs Human이었던 적이 있으면 거절한다. 그 뒤로는 오너가 닫거나 relay로 닫는다.
nhctl issue withdraw 42 --reason "전제가 사라졌습니다"                              # not planned로 닫는다
nhctl issue withdraw 42 --reason "#40과 같은 질문" --duplicate-of 40           # duplicate로 닫고 #40과 잇는다

# 오너의 댓글을 전달했다고 표시한다(운영 봇). 본문을 주지 않으면 "<Agent ID>에 전달했습니다"를 쓴다(language가 ko일 때).
# issue show --json의 marks에 owner-forward로 나온다. question 감시가 답이 오거나 이슈가 닫힐 때까지 따라간다.
nhctl issue comment 42 --reply-to <오너의 댓글 ID> --forwarded-to app:claude:api
```

nhctl이 만드는 이슈와 댓글은 모두 작성자를 밝히는 머리말로 시작합니다. `issue edit`로 이슈 본문을 고쳐도 머리말은 그대로이고, 누가 고쳤는지는 댓글로 남습니다.

```text
<!-- needs-human:v1 decision-request owner-mention -->
Agent    app:claude:main
Ref      inbox#42
Request  rq-42b4fcd3
```

## PR 전체 링크

PR에 관한 Approval이나 Decision에는 PR의 전체 링크(`https://github.com/<org>/<repo>/pull/<number>`)가 있어야 합니다. 이슈 저장소에서 `#<번호>`만 쓰면 이슈 저장소의 이슈를 가리키므로, 오너가 PR을
직접 찾아야 합니다.

- `issue create`, `issue edit`, `decision request`(`status set ... needs-human`도)는 링크가 빠진 글을 거절하고 아무것도 쓰지 않습니다(종료 코드 3).
  - Approval: 제목이나 본문이 PR을 말하면(`PR #12`, `PR(#12)`, `PR example-org/app#12`, `pull/12`) 본문에 전체 링크가 있어야 합니다. 판단 요청의 요약(`--body`)이 PR을 말하면 요약에도 있어야 합니다.
  - Decision: 제목만 봅니다. 본문에서 배경으로 언급한 PR은 막지 않습니다.
  - 제목에 번호로 적은 PR마다 그 PR의 링크가 있어야 합니다. "app#12와 app#99 머지"에는 링크가 둘 필요합니다. `example-org/app#12`나 `example-org/app #12`처럼 저장소까지 적었으면 링크도 그 저장소의 것이어야 합니다. 그래서
    브랜치처럼 `/`가 들어간 다른 이름은 번호 바로 앞에 쓰지 않습니다. "PR 머지: 로그인 수정(#3)"이나 "이슈 #3 수정 PR 머지"처럼 제목의 번호가 PR 번호가 아니거나 분명하지
    않으면 PR 링크가 하나만 있어도 됩니다. PR 이야기가 아닌데 번호가 있는 제목에는 "PR"이나 "머지"를 쓰지 않습니다.
- `PR`이나 "머지" 없이 `example-org/app#12`만 있는 제목이나 글은 이슈일 수도 있어 거절하지 않습니다. PR이면 전체 링크를 적습니다.
- 화면에서 눌러 그 PR로 갈 수 있는 링크만 셉니다. HTML 주석이나 코드 안의 주소, 글자가 없는 링크, 다른 곳으로 가는 링크에 글자로만 적힌 주소는 세지 않습니다. HTML 링크(`<a href="...">`)도 읽지 않습니다.
- 주소만 한 줄에 따로 적는 것이 가장 확실합니다. `.../pull/12를`처럼 뒤에 조사를 붙여 쓰면 GitHub가 조사까지 주소로 읽어 링크가 열리지 않습니다.
- 링크 없이 등록한 이슈는 `nhctl issue edit`로 본문을 고친 뒤 판단을 요청합니다.

## 작업 요청

오너가 에이전트에게 맡기는 일입니다(`type:request`). 오너가 이슈 양식 "작업 요청"으로 열거나, 세션에서 에이전트에게 등록하라고 합니다. 상태는 Draft → (Needs Human) → Ready → In Progress → Resolved로 바뀌고, Decided는
쓰지 않습니다. 양식으로 연 요청은 Draft로 시작합니다. 운영 봇이 다듬어 Ready로 둡니다. 해석을 더했으면 먼저 그 부분만 오너에게 묻습니다(Needs Human). 오너의 지시로 에이전트가 등록한 요청은 Ready로 시작합니다.

```bash
# 등록. --to는 받을 에이전트다(작업 요청에만 쓴다). 주지 않으면 운영 봇이 고른다.
nhctl issue template --type request > body.md           # 만든 뒤 내용을 채운다
nhctl issue create --type request --project app --priority P2 [--to app:claude:api] --title "로그 정리 스크립트" --body-file body.md

# 보내기(운영 봇, 또는 자기 프로젝트의 조율 세션). 이슈에 기록을 남기고 세션을 찾는 방법을 출력한다.
nhctl request route 50 [--to app:claude:api] [--reason "API에 관한 일이라서"]

# 받기(받을 에이전트). In Progress로 바꾸고 댓글로 알린다.
nhctl request accept 50 [--body "오늘 시작합니다"]

# 끝내기(받은 에이전트나 운영 봇). 결과와 링크를 남기고 Resolved로 닫는다.
nhctl status set 50 resolved --body "결과: <PR 링크> 머지, 사용법은 README에 있음"

# 받을 에이전트 고르기: 맡은 일(description), 터미널 제목, 조율 세션 여부
nhctl agents [--project app] [--json]

# 프로젝트마다의 저장소와 업스트림(새 이슈, 머지 감사, 기다리는 수정). 정하지 않은 옵션은 기본값으로 나온다.
nhctl projects [--project app] [--json]
```

- 받을 에이전트는 마지막 배정 기록(`request route`)의 에이전트입니다. 기록이 없으면 등록할 때 `--to`로 준 에이전트(머리말의 `To`), 그것도 없으면 양식에 적힌 에이전트입니다. 정해져 있으면 그 에이전트와 운영 봇만 `accept`할 수 있고,
  정해지지 않았으면 그 프로젝트의 어느 에이전트나 할 수 있습니다. 다른 에이전트가 이미 받은 요청은 거절합니다. 양식의 받을 에이전트 칸에 Registry의 Agent ID 하나가 아닌 다른 글이 있으면,
  `request route --to`로 에이전트를 정할 때까지 아무도 받을 수 없습니다. 그 칸보다 위에 메모를 덧붙였을 때도 마찬가지입니다. 메모 아래의 칸이 양식의 답인지 인용한 글인지 nhctl이 구별할 수 없기 때문입니다.
  메모는 댓글이나 선택 칸 아래의 본문에 적습니다.
- `request route`에는 `route` 권한(운영 봇)이 필요하고, 프로젝트의 조율 세션(`registry/projects.yaml`의 `coordinator`)도 쓸 수 있습니다. `--to`를 주지 않으면 이슈에 적힌 에이전트에게, 없으면 조율 세션에 보냅니다. Draft는
  보내지 않습니다. 세션에 실제로 전하려면 `orca orchestration send --type handoff`도 함께 씁니다.
- `accept`에는 `accept` 권한이 필요합니다. 요청이 Ready이거나, Needs Human인데 마지막 판단 요청에 오너가 이슈 댓글로 답했거나, In Progress인데 받은 에이전트가 없을 때(다른 에이전트에게 다시 배정한 직후 등) 받을 수 있습니다. nhctl은 그 판단 요청 뒤에 오너 댓글이 있는지만 봅니다. 오너가 질문에 답한 것이 맞는지는 댓글을 읽고 확인합니다. 오너가 세션에서만 답했으면
  운영 봇이 먼저 Ready로 바꿔야 합니다. In Progress로 되돌리거나 Resolved로 닫는 것은 받은 에이전트와 운영 봇만 할 수 있습니다. 닫을 때는
  `--body`나 `--body-file`로 결과를 적어야 합니다.
- Draft와 Ready는 운영 봇만 정합니다(`status set <번호> ready`).
- 질문은 그 요청 이슈에서 합니다(`decision request`를 쓰면 Needs Human이 됩니다). PR의 머지 판단이 필요하면 Approval을 등록하고 `--related <요청 번호>`로 잇습니다.

## 프로젝트, 우선순위, Blocking 고치기

- 도구 자체에 관한 이슈(nhctl, 도구에 관한 결정, 시험, 운영 규칙)는 도구 프로젝트에 둡니다. 예시 Registry에서는 `--project needs-human`입니다. 이 프로젝트에는 운영 봇만 이슈를 등록할 수 있고, 등록된 이슈도 운영 봇이 맡습니다. 다른 에이전트는 자기 프로젝트에 등록한 뒤 `issue set`으로 옮깁니다. 옮긴 뒤에는 그 이슈를 읽을 수만 있고, 답은 운영 봇이 대신 올립니다. `app` 같은 프로젝트에는 그 프로젝트의 결정, 검토, 승인만
  둡니다.
- 이 라벨이 틀렸으면 `issue set`으로 고칩니다. 오너의 `gh`로 바꾸면 오너가 한 일로 보여 webhook 자동화가 시작됩니다.

```bash
nhctl issue set 21 --project needs-human --body "nhctl 권한 시험입니다."
nhctl issue set 15 --priority P0 --blocking --body "릴리스가 막혀 있습니다."
nhctl issue set 15 --no-blocking
```

- 그 종류의 라벨만 바꾸고, 무엇을 왜 바꿨는지(`--body`) 짧은 댓글을 남깁니다. 닫힌 이슈에도 쓸 수 있습니다. 바뀌는 것이 없으면 아무것도 쓰지 않습니다.
- 프로젝트 에이전트는 이슈를 다른 프로젝트로 옮길 수 없습니다. 도구 프로젝트로는 옮길 수 있습니다(그 밖에는 종료 코드 3). 옮겨야 하면 운영 봇에게 맡깁니다.
- `--type`과 `--status`는 거절합니다(종료 코드 3). 유형은 바뀌지 않고, 상태는 `status set`으로 바꿉니다.
- `triage` 권한이 필요합니다. 프로젝트 에이전트는 자기 프로젝트의 이슈만 고칩니다([Agent ID](#agent-id)).

## 질문 고치기

오너의 답을 기다리는 질문이 바뀌면 댓글만 달지 말고 이슈의 제목과 본문을 고칩니다. 그러지 않으면 제목과 보드에 예전 질문이 그대로 남습니다.

```bash
nhctl issue edit 42 --title "남은 한 가지 안으로 갈까요?" --reason "다른 안을 버렸습니다."
nhctl issue edit 42 --body-file body.md --reason "선택지를 다시 썼습니다."
```

- `edit` 권한이 필요하고, 이슈를 등록한 에이전트(머리말의 `Agent`)와 운영 봇만 쓸 수 있습니다. 다른 에이전트는 댓글을 답니다.
- 열린 이슈만 고칠 수 있습니다. 닫혔거나 Decided, Resolved인 이슈는 거절합니다(종료 코드 3). 새 결정이 필요하면 새 이슈를 등록하고 `--related`로 잇습니다.
- 본문의 머리말(`<!-- needs-human:v1 -->` 표시와 `Agent`, `Related` 줄)은 그대로 두고 그 아래의 글만 바꿉니다. `--body`에 머리말이 있어도 원래 머리말을 씁니다.
- `--reason`은 꼭 줍니다. 무엇이 바뀌었는지 알리는 댓글에 들어가고, 이전 제목과 본문은 접힌 `<details>`에 남습니다.
- 상태와 라벨은 그대로이고 오너를 다시 멘션하지 않습니다. 오너를 멘션하는 제목, 본문, 사유는 거절합니다.
- 바뀌는 것이 없으면 아무것도 쓰지 않습니다.

## 이슈 사이의 관계

```bash
# 등록할 때: #30보다 먼저 정하지 않고(--blocked-by), #31과 관련 있음(--related)
nhctl issue create --type decision --project app --priority P1 --title "..." --body-file body.md \
  --blocked-by 30 --related 31

# 나중에 더하거나 뺀다. 15와 inbox#15를 모두 쓸 수 있다. 여러 개는 쉼표로 나눈다.
nhctl issue relate 15 --blocked-by 30
nhctl issue relate 15 --related 31 [--remove]

# 이어진 이슈 보기
nhctl issue show 15                  # blocked_by, blocking, related
nhctl issue related 15 [--json]      # 양방향 의존성과 관련 이슈, 본문과 댓글의 언급
```

- `--blocked-by`는 GitHub의 이슈 의존성으로 저장합니다. 이 이슈를 막고 있는 이슈부터 정해야 한다는 뜻입니다. nhctl이 강제하지는 않고, 아직 열려 있는 이슈를 알려 주기만 합니다.
- `--related`는 막지 않습니다. GitHub에는 이런 관계가 없어서 nhctl이 머리말의 `Related`, `Unrelated` 줄에 적습니다(등록할 때는 본문, 나중에는 댓글). 어느 이슈에 적혀 있든 양쪽에서 셉니다.
- `issue related --json`의 `links` 항목은 `{"ref", "number", "title", "state", "status", "type", "url", "relations": ["blocked_by"|"blocking"|"related"|"mention"], "related_recorded_on", "mention": {"out", "in"}}`입니다.
- `decision relay`나 `status set ... resolved`로 이슈를 마치면, 이 이슈가 막고 있던 열린 이슈와 관련된 열린 이슈, 그리고 이 이슈를 막고 있는데 아직 열려 있는 이슈도 출력합니다. `--json`에서는 `follow_up`과
  `open_blocked_by`에 있습니다.
- 운영 봇은 결정마다 `nhctl issue related <번호> --json`으로 이어진 이슈를 다시 봅니다.

## 결정과 거절하는 명령

- 오너가 명시적으로 결정하거나, 승인하거나, 취소하거나, 중복이라고 하면 그 말을 들은 에이전트가 `nhctl decision relay`로 오너의 말과 언제 어디서 들었는지를 기록합니다. 결정은 Decided로 닫고(`completed`), 취소(`--outcome not-planned`)와
  중복(`--outcome duplicate`)은 그 사유로 닫아 Resolved로 둡니다. 이 기록은 오너가 자기 계정으로 쓴 결정 기록과 효력이 같습니다. 원문, 출처, 시각 가운데 하나라도 없으면 거절하고, Discussion과 Review에도 쓸 수
  없습니다. `relay` 권한이 필요합니다.
- 오너의 지시 없이 결정을 확정하는 명령은 없습니다. `nhctl status set <번호> decided`, `nhctl decision record`, `nhctl issue close`는 거절합니다(종료 코드 3). 오너의 형식으로 쓴 결정 기록(`결정:`이나 `Decision:` 줄)이 있는 글도
  거절합니다.
- 오너는 이 형식으로 직접 기록해도 됩니다. 댓글에 `결정: B 안`(또는 `Decision: option B`)처럼 항목마다 한 줄씩만 적고 다른 글은 넣지 않습니다. 그다음 이슈를 닫거나 보드 카드를 Decided로 옮깁니다. 댓글만으로는 이슈가 닫히지 않습니다.
  nhctl은 이런 댓글만 결정 기록으로 봅니다. 다른 댓글은 운영 봇이 읽습니다. 답이 들어 있으면 조건이 붙은 답("Approve #12 pending CI"나 결정 아래에 조건을 덧붙인 댓글)도 조건과 함께 기록합니다. 아직 정하지 않았다는
  댓글("미정", "TBD")이면 기록하지 않습니다. 질문은 그대로 열어 두고 오너에게 묻습니다. 자세한 것은 [design.md의 "Decision records"](../../design.md#decision-records)에 있습니다. nhctl이 한국어로 쓴 댓글에서 design.md의
  "결정 기록"이라고 하는 절이 이곳입니다.

## 같은 답과 지금 유효한 기록

여러 실행이 오너의 같은 답을 동시에 처리할 수 있습니다. 그래도 기록은 한 번만 남습니다.

- **같은 답.** 댓글(`--comment`)은 댓글 ID와 `updated_at`이 같으면 같은 답입니다. 지금 유효한 기록의 댓글을 고쳤어도 내용이 그대로면 새 답이 아닙니다. 세션이나 채팅의 답(`--quote`)은 지금 유효한 기록과 원문과 시각이 같으면
  같은 답입니다. 이때 nhctl은 전달 기록을 하나 더 쓰지 않고, `--json`의 `recorded`는 `false`입니다. 그다음은 이미 있는 기록에 따라 다릅니다.
  - 기록이 끝나 있고 이슈가 닫혀 있으면 누가 언제 어디에 기록했는지와 함께 "this answer is already recorded"라고 알리고 0으로 끝납니다. 이 답이 지금도 유효하다는 뜻은 아닙니다. 더 늦은 답이 유효하면 `valid`가
    `false`입니다.
  - 기록을 쓴 실행이 라벨을 바꾸고 이슈를 닫기 전에 멈췄으면, 나머지를 마치고 0으로 끝납니다. `resumed`가 `true`입니다.
  - 그 기록 뒤에 이슈가 다시 열렸거나, 더 늦은 결정이 유효하거나, 처리하지 않은 더 늦은 오너 댓글이 있으면 거절하고(종료 코드 3) 이유를 알립니다. 다시 열린 이슈면 오너에게 새 답을 받습니다.
  - 오너가 결정 기록 형식으로 직접 쓴 댓글이면 이슈가 닫혀 있는지에 따라 다릅니다. 닫힌 이슈에서는 "the owner wrote this decision record"라고 알리고 아무것도 바꾸지 않습니다. 열린 이슈에서는 다른 답과 똑같이 전달 기록을 쓰고
    이슈를 닫습니다(`recorded`가 `true`).
  - 운영 봇처럼 다른 에이전트가 물은 질문의 답을 기록할 때, `resumed`가 `true`이거나 오너가 직접 쓴 기록이면 결정이 전달됐는지 아직 알 수 없습니다. 직접 기록했을 때와 똑같이 전달까지 합니다.
- **댓글일 수 있는 답.** `--at`으로 준 시각과 초까지 같은 때에 오너가 댓글을 쓰거나 고쳤으면, `--quote`로 준 새 답은 거절합니다(종료 코드 3). 그 댓글이 바로 이 답이면 메시지에 나온 `--comment`와 `--at`을 씁니다. 오너가 다른 곳에서 답한 것이면 시각을 확인하고, 시각이 맞으면 어느 답이 유효한지 오너에게 묻습니다. 이미 기록한 댓글을 오너가 나중에 다시 고쳤을 때,
  기록할 당시의 시각을 준 경우도 같습니다.
- **더 늦은 오너 댓글.** 아무도 처리하지 않은 댓글이 있으면, 이미 Decided이거나 답이 이미 기록된 열린 이슈는 닫지 않습니다(종료 코드 3). 그 댓글이 답을 바꿀 수 있기 때문입니다. 답을 바꾸는 댓글이면 그 댓글을 기록하고, 아니면
  `issue comment --reply-to`로 답한 뒤 명령을 다시 실행합니다. `board sync`도 이런 이슈를 닫지 않고 실행할 때마다 알립니다.
- **새 답.** 오너가 마음을 바꾸거나 댓글의 내용을 고치면 닫힌 이슈에도 새로 기록합니다.
- **지금 유효한 기록.** 마지막에 쓴 기록이 아니라 오너의 가장 늦은 답입니다. `nhctl decision show`는 `[current]`로 표시합니다. `--json`에서는 `latest_record`에 있고, 아무도 처리하지 않은 더 늦은 오너 댓글은 `later_owner_comments`에 있습니다.
  기록 없이 닫힌 Decision이나 Approval에서는 처리되지 않은 오너 댓글을 모두 보여 줍니다.
- **더 이른 답.** 더 늦은 답이 이미 기록돼 있으면 이른 답은 거절합니다(종료 코드 3). 그러지 않으면 이른 답이 마지막 결정처럼 보이기 때문입니다. 시각은 nhctl이 아는 시간대(`Z`, `UTC`, `KST`, `+01:00` 같은 오프셋)가 있어야 비교할 수 있습니다. 시간대가 없으면 마지막에 기록한 답이 유효해집니다.
  nhctl이 순서 때문에 답을 거절하면 오너에게 묻습니다. 오너가 이 답이 최종이라고 확인하면 `--replaces <지금 유효한 기록의 댓글 ID>`를 붙여 기록합니다.
- **동시 실행.** 이슈마다 잠금 `<state_dir>/relay/<번호>.lock`이 있고, 읽기부터 닫기까지 잡고 있습니다. 60초 안에 잠금을 얻지 못하면 아무것도 쓰지 않고 실패합니다.
- **도중에 멈춘 기록.** 진행 상태는 `<state_dir>/relay/<번호>.json`에 있습니다. 이슈를 닫기 전에 멈췄으면 같은 `relay`나 `decision resume`이 마칩니다. 댓글을 썼는지 nhctl이 알 수 없거나 전에 쓴 기록을 찾지 못하면, 다시 쓰지 않고 이슈를
  확인해 달라고 합니다. 닫힌 이슈의 결정을 바꾸는 경우도 같아서 라벨과 닫은 사유까지 마칩니다.

한계:

- 잠금과 진행 상태는 한 컴퓨터 안에서만 동작합니다. 두 컴퓨터에서 동시에 기록하면 기록이 둘 생길 수 있습니다.
- 세션의 답은 받은 시각에 의존합니다. 같은 답을 다른 시각으로 넣거나, 오너가 다른 곳에서 되풀이한 같은 결정을 넣으면 따로 기록됩니다.

## 보드 즉시 반영

이슈를 등록하거나 라벨, 상태를 바꾸는 명령은 끝나기 전에 그 이슈의 보드 항목을 라벨에 맞춥니다. 보드에 없으면 추가하고 Status, Kind, Project, Priority, Blocking을 채웁니다. 그래서 오너는 판단 요청을 바로 Needs me 뷰에서 봅니다.

- `issue create`, `issue set`, `issue withdraw`, `status set`, `decision request`, `decision relay`, `decision resume`, `request accept`가 합니다. 댓글만 쓰는 명령(`issue comment`, `review request`, `request route`)과 제목, 본문, 관계만 바꾸는 명령(`issue edit`,
  `issue relate`)은 하지 않습니다.
- 이 이슈 하나에 `board sync`의 규칙을 그대로 쓰고, 보드 말고는 바꿀 것이 없을 때만 씁니다. 비교 기준(`board-sync.json`)의 항목도 고치므로, 다음 `board sync`가 이 변경을 오너가 옮긴 카드로 보지 않습니다.
- 오너가 카드를 옮겼는데 아직 라벨에 없거나 라벨과 보드가 모두 바뀌었으면, 아무것도 쓰지 않고 `board sync`에 맡깁니다.
- 오너의 `gh` 로그인을 씁니다. 성공하면 아무것도 출력하지 않습니다. 실패하거나 미루면 stderr에 한 줄을 씁니다. 종료 코드와 stdout(`--json`도)은 그대로이고, 나머지는 매시간 실행하는 `board sync`가 합니다.

  ```text
  nhctl: could not update the board right away (<reason>). The hourly board sync will do it.
  nhctl: #42: board update postponed (<reason>). The hourly board sync will do it.
  ```

- `board sync`의 잠금을 함께 씁니다. 다른 실행이 끝나기를 20초까지 기다리고, 그래도 안 되면 그만둡니다.
- `NHCTL_NO_BOARD_SYNC=1`이면 하지 않습니다. 시험이나 한꺼번에 많이 바꾸는 작업에 씁니다.

## board sync

```bash
nhctl --agent global:claude:operator board sync --dry-run   # 바뀔 것만 출력한다
nhctl --agent global:claude:operator board sync
nhctl --agent global:claude:operator board sync --json      # 자동화에 쓸 JSON 한 줄
```

- 운영 봇이 매시간 `nhctl self-update --automatic` 다음에 실행합니다. nhctl이 바꾼 라벨은 이미 보드에 있으므로, 주로 오너가 옮긴 카드와 실패했거나 미룬 반영을 처리합니다.
- 규칙은 [design.md의 "Syncing labels and the board"](../../design.md#syncing-labels-and-the-board)에 있습니다. 이슈를 보드에 추가하고, 라벨을 보드에 복제하고, 오너가 옮긴 것은 라벨에 옮깁니다. 닫힌 이슈의 상태를 정하고, 충돌은 댓글로 알리고, 빠진
  것(결정 기록, Decision이나 Approval 닫기)은 오너에게 요청합니다.
- 비교 기준은 상태 폴더의 `board-sync.json`입니다. 상태 폴더는 `--state-dir`, `NHCTL_STATE_DIR`, 설정 `paths.state_dir`, `$XDG_STATE_HOME/needs-human`, `~/.local/state/needs-human` 순서로 정합니다.
- 같은 비교 기준을 쓰는 실행이 둘이면 뒤의 실행은 60초까지 기다린 뒤 거절합니다. `--dry-run`은 기다리지 않으므로 다른 실행이 진행되는 중간 상태가 보일 수 있습니다.
- Auto-archive가 보관한 항목도 읽습니다. 닫힌 이슈의 보관된 항목은 그대로 둡니다. 이슈가 다시 열렸으면 보관을 풀고 맞춥니다. 즉시 반영도 똑같이 합니다.

결과:

- 바꿀 것도 확인할 것도 없으면 `No changes`를 출력합니다(`--dry-run`이면 `[dry-run] No changes`).
- `--json`은 아래처럼 JSON 한 줄을 출력합니다. `changed`는 바꿀 것이 있었으면 `true`입니다. 모두 썼다는 뜻은 아니므로, 성공했는지는 종료 코드와 `summary.errors`, 항목의 `error`로 확인합니다. `items`에는 바뀌었거나, 확인이 필요하거나, 실패한 이슈만 있습니다.

  ```json
  {"changed": false, "dry_run": false, "summary": {"issues": 3, "added": 0, "unarchived": 0, "board_fields": 0, "label_fields": 0, "issue_updates": 0, "comments": 0, "conflicts": 0, "problems": 0, "errors": 0}, "items": [], "state_file": "/Users/.../board-sync.json"}
  ```

  항목 하나는 `{"number", "title", "changes": [글], "problems": [글], "error": 글 또는 null}`입니다.
- 쓰지 못한 이슈가 있으면 종료 코드가 1이고, 없으면 0입니다. 실패한 항목은 비교 기준을 고치지 않으므로 다음 실행이 다시 처리합니다.

## 설치와 점검

`nhctl setup`은 needs-human을 단계별로 설치하고, 이미 있는 설치를 점검합니다. 전체 순서와 상태의 뜻은 [install.md](install.md)에 있습니다. 이 명령들은 오너의 `gh` 로그인으로
동작합니다. 키, 설치, webhook이 되는지 볼 때는 App으로도 GitHub를 호출하고, `trial`은 App으로 이슈를 등록합니다.

```bash
nhctl setup status [<단계>] [--json]                     # 설치가 어디까지 됐는지. 단계를 주면 그 단계를 자세히
nhctl setup plan <단계> [<옵션>]                         # 그 단계가 무엇을 바꾸는지
nhctl setup apply <단계> [<옵션>] --yes --plan <ID>      # 이 계획을 실행한다
nhctl setup adopt <대상> --id <ID> --yes                 # 이미 있는 것을 쓴다
nhctl setup confirm <대상> --yes                         # 사람이 화면에서 확인한 것을 적어 둔다
nhctl setup health [--since <시각>]                      # 마지막 정기 점검이 모두 읽었는지
nhctl setup app                                          # 사람이 실행한다. 브라우저에서 GitHub App을 만든다
nhctl setup import-key <파일>                            # 사람이 실행한다. App의 키를 Keychain에 넣는다
```

- 단계는 다음 순서입니다: `install`, `system`, `settings`, `repository`, `project`, `labels`, `board`, `views`, `workflows`, `forms`, `app`, `installation`, `watches`, `skills`, `rules`, `bot`, `connectors`, `webhook`, `automations`, `trial`.
  단계의 옵션은 `nhctl setup plan <단계> --help`로 봅니다.
- `status`, `plan`, `health`는 아무것도 바꾸지 않습니다. `status`는 남은 것이 있을 때, `plan`은 단계가 막혔거나 읽지 못했을 때, `health`는 읽지 못한 것이 있을 때 1로 끝납니다. 운영 봇이 없으면 정기 점검도 없으므로 `health`는 그렇게 알려 주고 0으로 끝납니다.
- `apply`는 이 ID의 계획만 실행합니다. GitHub, Orca, 파일, 옵션 가운데 하나라도 `plan`이 본 것과 다르면 아무것도 바꾸지 않고 멈춥니다. 할 일을 다 했어도 사람이 할 일이 남은 단계면
  1로 끝납니다.
- `apply`가 도중에 끊겼으면 그 단계를 다시 plan하고 apply합니다. 만들기 시작했는데 찾을 수 없는 것은 두 번 만들지 않습니다.
- `setup` 앞에 `--instance <폴더>`를 쓰면 다른 인스턴스에서 동작합니다([설정과 폴더](#설정과-폴더)).
- `app`과 `import-key`는 터미널에서만 실행되고, 키를 출력하지 않습니다.

## 설정과 폴더

인스턴스마다 다른 값은 인스턴스 폴더의 `config/instance.yaml`에 있습니다. 키의 뜻은
[templates/instance/config/instance.yaml](../../../templates/instance/config/instance.yaml)에 적었습니다. 비밀(키, 토큰, webhook 주소)은 넣지 않습니다.

인스턴스 폴더는 다음 순서로 찾습니다. 명령 앞의 `--instance <폴더>`(예: `nhctl --instance <폴더> issue list`), 환경 변수 `NHCTL_INSTANCE_DIR`, `~/.config/needs-human/instance`에 적힌 경로입니다. 믿을 수 없는 저장소의 설정을 읽지 않도록 현재 폴더에서는
찾지 않습니다. `NHCTL_INSTANCE_DIR`이나 파일이 비어 있거나 절대 경로가 아니면 다음 것을 쓰지 않고 멈춥니다.

```bash
nhctl config check                         # 설정, Registry, 이슈 양식이 서로 맞는지
nhctl config show [--json]                 # 설정 파일과 모든 값
nhctl config get operator.agent_id         # 값 하나. 스크립트에 쓴다
nhctl config render <템플릿> --set ITEM="7번 항목"   # 스킬 템플릿의 {{NAME}} 자리를 채워 출력한다
```

- `config`와 `setup`에는 App 토큰이 필요 없습니다. `setup status`와 `self-update`는 설정을 읽을 수 없을 때도 실행됩니다.
- `config check`는 문제를 모두 알리고, 하나라도 있으면 1로 끝납니다. 모르는 키도 문제로 봅니다. 다른 명령은 모르는 키를 경고만 합니다.
- `render`는 설정과 Registry에서 오는 자리를 채우고([setup.md의 "템플릿 채우기"](setup.md#템플릿-채우기)), 나머지는 `--set`에서 가져옵니다. 채우지 못한 자리가 있거나 `--set`에 템플릿에 없는 이름이 있으면 아무것도 출력하지 않고 1로 끝납니다.
- 상태 폴더(`paths.state_dir`, `paths.hourly_dir`, `paths.watch_dir`)는 이슈 저장소 하나의 것입니다. 처음 쓴 저장소의 이름이 그 폴더의 `repository.txt`에 남습니다. 다른 저장소의 설정으로 쓰면 nhctl이 멈춥니다. 번호가 같은 이슈의 기록이 섞이지
  않게 하려는 것입니다. 인스턴스가 여럿이면 저마다 다른 `paths.state_dir`을 정합니다. 나머지 둘은 적지 않거나(그러면 그 안에 만듭니다) 역시 서로 다른 폴더로 정합니다. 경로는 모두 절대 경로로 적습니다(`~`는 쓸 수 있습니다).

## 갱신

```bash
nhctl self-update          # 도구 폴더를, 이어서 인스턴스 폴더를 fast-forward한다
nhctl self-update --automatic   # 사람이 시키지 않은 실행에 쓴다. update.automatic을 따른다
nhctl self-update --to <commit>   # 더 새 버전이 있어도 도구를 바로 이 버전으로 갱신한다
nhctl self-update --json   # {"status": "updated"|"up_to_date"|"available"|"refused", "before", "after", "commits", "reason", "repo", "checkouts": [...]}
```

- 도구 폴더는 실행한 `nhctl`이 들어 있는 폴더이고 `release` 브랜치를 따릅니다(설정 `update.tool_branch`). 인스턴스 폴더는 `main`을 따릅니다.
- 폴더가 그 브랜치에 있고, 추적 중인 파일에 바뀐 내용이 없고, fast-forward할 수 있을 때만 갱신합니다. 아니면 이유를 알립니다. git이 바깥 저장소의 일부로 보는 폴더는 거절합니다. 바깥 저장소를 갱신하지 않기 위해서입니다.
- 한쪽이 거절돼도 다른 쪽은 갱신합니다. 이때 `status`는 `refused`이고 종료 코드는 1입니다. `--json`의 바깥쪽에서 `status`와 `reason`은 두 폴더를 합친 값이고, `repo`, `before`, `after`, `commits`는
  도구 폴더의 값입니다. 폴더마다의 값은 `checkouts`에 있습니다.
- 두 실행이 겹치지 않게 폴더마다 `.git/needs-human/`에 잠금을 둡니다. 상태 폴더를 쓰지 않으므로 설정이 잘못돼 있어도 갱신할 수 있습니다. 10초 안에 잠금을 얻지 못하면 거절합니다. 잠금은 프로세스가 끝나면 풀리므로, 남은 파일이 다음 실행을 막지 않습니다.
- 운영 봇은 도구나 이슈 저장소의 머지를 확인한 직후와 매시간 `board sync` 전에 `nhctl self-update --automatic`을 실행합니다.
- 설정이 `update.automatic: false`이면 `--automatic`은 도구 폴더를 바꾸지 않습니다. fetch만 하고, 새 버전이 있으면 이 폴더의 `status`는 `available`, `after`는 새 버전의 커밋, `commits`는 새 커밋의 수입니다. 이것은 실패가 아닙니다. 종료 코드는 거절된 폴더가 있을 때만 1입니다. 인스턴스 폴더를 먼저
  갱신하므로 바뀐 설정이 바로 적용됩니다. 설정 파일의 다른 곳이 잘못됐으면 파일의 `automatic` 줄을 따릅니다. 파일이 없거나 값이 잘못됐으면 도구 폴더의 갱신을 거절합니다. `--automatic` 없이 실행하면 이 설정을 따르지 않습니다. 고르는 방법은
  [operations.md의 "도구의 자동 갱신"](operations.md#도구의-자동-갱신)에 있습니다.

`config`와 `setup`을 뺀 다른 명령은 폴더마다 한 시간에 한 번까지 제한 시간을 짧게 두고 `git fetch`를 실행합니다. 명령 한 번에 많아야 폴더 하나를 fetch합니다. 그다음 두 폴더를 마지막으로 fetch한 상태와 비교해, 뒤처진 폴더마다 stderr에 한 줄을 씁니다.
이 확인을 가장 먼저 하므로, 뒤이어 거절되는 명령도 확인은 합니다.

```text
nhctl is behind the remote (commits: 2). Update with `nhctl self-update`.
The instance folder is behind the remote (commits: 1). Update with `nhctl self-update`.
```

- nhctl이 스스로 pull하지는 않습니다. 이 메시지가 보이면 하던 일을 계속하고 직접 pull하지 않습니다. 폴더는 운영 봇이 갱신합니다.
- `update.automatic: false`이면 첫 줄의 끝이 다릅니다: `It is updated only when the owner says so (update.automatic is false).`
- 네트워크가 없는 등의 이유로 fetch가 실패하면 마지막으로 받아 둔 내용과 비교합니다. fetch가 너무 오래 걸리거나 폴더가 git 저장소가 아니면 아무것도 쓰지 않습니다. stdout(`--json`도)은 그대로입니다.
- `NHCTL_NO_UPDATE_CHECK=1`이면 확인하지 않습니다.
