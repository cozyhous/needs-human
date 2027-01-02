<!-- Translated from docs/manual/en/watches.md, SHA-256 48445ba1ce0cb6e1169f4e8945dd7c747445ebf3ccb822f52afc90e6b5460beb -->

# 1시간 점검과 감시

운영 봇의 정기 점검이 무엇을 보는지, 결과를 어디에 남기는지, 선택 감시를 어떻게 켜는지 설명합니다. 1시간 점검 자체는 [setup.md의 10단계](setup.md#10-1시간-점검과-감시)나 `nhctl setup`으로 만듭니다.
운영 봇이 없으면 해당하지 않습니다. 전체 문서는 [문서 목록](../../../README.ko.md#문서)에 있습니다.

자리표시자(`<...>`)는 [setup.md](setup.md#자리표시자와-설정)에 설명이 있습니다. `orca automations create`는 자기 터미널이나 일반 세션, 봇의 Home Chat에서 실행하고, 봇의 다른 채팅에서는 실행하지 않습니다([이유](install.md#어느-세션에서-할지)).

이 문서의 명령을 실행하기 전에, 명령을 실행할 셸에서 아래 두 값을 정합니다. 새 셸을 열 때마다 다시 정합니다. 에이전트는 호출할 때마다 새 셸을 쓸 수 있습니다. 그때는 같은 호출 안에서 명령보다 위에, 한 줄에 하나씩 이 줄을 먼저 넣습니다. `$S`가 비어 있으면 자동화에 잘못된 경로가 들어가고 점검이 한 번도 실행되지 않습니다.

```bash
T=<tool-dir>/skills/needs-human-operator/templates
S=$HOME/.agents/skills/needs-human-operator/scripts
mkdir -p <instance-dir>/tmp     # 프롬프트를 둘 폴더
```

## 감시와 결과

모든 자동화의 precheck는 `skills/needs-human-operator/scripts/nh_watch_precheck.py`입니다. 이름을 적은 감시만 돌립니다. `--hourly`를 주면
`nh-hourly-precheck.sh`를 먼저 돌립니다.

| 감시 | 알리는 것 | 스크립트 | 처음 한 번 |
| --- | --- | --- | --- |
| `request` | 보낸 작업 요청이 바뀌었거나, 오래 아무도 받지 않았거나, 오래 소식이 없음 | `nh_request_watch.py` | `init` |
| `decision` | 결정에 남은 일이 있음: 다른 질문에 준 영향 확인, 전달, 늦게 달린 오너 댓글 확인, 쓰다 멈춘 기록 마무리 | `nh_decision_impact.py` | `init` |
| `question` | 에이전트에게 전달한 오너의 질문에 오래 답이 없음 | `nh_question_watch.py` | 없음 |
| `agent-wait` | 프로젝트 세션이 오너에게 묻고 오래 쉬고 있음(질문이 모두 이미 이슈로 올라가 있으면 제외) | `nh_agent_wait.py` | 없음(첫 `check`부터 기다리는 세션을 알림) |
| `issue` | 등록한 GitHub 이슈나 저장소가 바뀜 | `nh_issue_watch.py` | `add`, `add-repo` |
| `upstream` | 프로젝트가 수정을 기다리는 업스트림에 새 릴리스가 나왔거나, 고정한 리비전이 바뀌었거나, 기다리던 커밋이 릴리스에 들어감 | `nh_upstream_watch.py` | 없음(첫 `check`가 비교 기준) |

- 감시마다 `<watch-dir>/<감시>/`에 상태와 결과를 둡니다. 시간 기준과 질문을 찾는 표현은 `watch.*` 설정입니다
  ([templates/instance/config/instance.yaml](../../../templates/instance/config/instance.yaml)). 정하지 않으면 기본값을 씁니다.
- 감시가 오류로 멈추거나 제한 시간을 넘기면 바로 운영 봇을 깨우고, 이유를 `<watch-dir>/<감시>/error.txt`에 남깁니다.
- 감시가 정상 종료했지만 GitHub나 nhctl에서 읽지 못한 것이 있으면 `error.txt`를 만들지 않습니다. `issue`와 `agent-wait`는 바로 봇을 깨우고 이유를 결과의 `errors`에 적습니다. `agent-wait`가 세션의 메시지에 나온 이슈를 읽지 못한 것뿐이면 그 세션을 보고하고 이유를 그 항목의 `control_plane_error`에 적습니다. 이런 실패는
  대부분 다음 점검에서 사라지므로, `request`, `decision`, `question`, `upstream`은 처음에는 횟수만 셉니다. 세 번 연속으로 실패하면(`upstream`은 같은 대상에서) 그때 이유를 `errors`에 적고 봇을
  깨웁니다. 그 전에는 결과에 아무것도 나오지 않습니다.
- 명령이 잘못돼 감시를 실행하지 못했으면 이유는 `<watch-dir>/precheck/<자동화>/error.txt`에 있습니다. 설정을 읽지 못해 `<watch-dir>`을 알 수 없거나 그 폴더에 쓸 수 없으면
  `~/.local/state/needs-human/watch/precheck/<자동화>/error.txt`에 있습니다(시험하려고 `NH_WATCH_DIR`이나 `NHCTL_STATE_DIR`을 정했으면 그 아래). 그 기본 폴더나 바로 위의 상태 폴더를
  이미 어느 저장소가 쓰고 있으면, nhctl이 알려 준 저장소가 같을 때만 씁니다. 설정을 읽지 못하면 비교할 수 없으므로 이유를 stderr에만 냅니다.
- `<자동화>`는 명령의 `--name`입니다. 자동화마다 다른 이름을 씁니다(`hourly`, `agent-wait`, `issue`). 프롬프트가 이 이름으로 파일을 찾으므로, 이름을 바꾸면 프롬프트도 바꿉니다.
  `--name`이 없으면 감시를 실행하지 않고 이유를 `precheck/unnamed/error.txt`에 남깁니다. 이 파일은 명령을 고친 뒤 직접 지웁니다.
- 운영 봇은 `request`, `agent-wait`, `issue`, `upstream`의 결과를 스크립트의 `take`로 꺼냅니다. 꺼낸 파일은 `taken/`으로 옮겨져 다시 나오지 않습니다. 변경이 들어 있는데 아무도 꺼내지 않은
  결과는 남겨 두었다가, `take`가 나중 결과와 함께 넘깁니다. 오류만 들어 있는 결과는 다음 결과로 바뀝니다.
- `question` 감시는 점검할 때마다 열린 이슈의 댓글을 모두 읽습니다. `issue comment --forwarded-to`로 표시한 것만 따라가므로, 표시 없이 전달한 예전 질문은 보지 않습니다.
- 점검은 결과를 먼저 쓰고 상태를 나중에 저장합니다. 그 사이에 멈추면 다음 점검이 같은 변경을 다시 알립니다.
- 실패한 감시를 직접 다시 돌릴 때는 `--name retry`와 그 감시의 이름만 적습니다.
- `<watch-dir>/last-run-<감시>.json`에서 감시가 마지막으로 끝난 시각, 종료 코드, 걸린 시간을 봅니다.

## 1시간 점검이 하는 일

`nh-hourly-precheck.sh`가 하는 일:

1. `nhctl self-update --automatic --json`
2. 설정에서 운영 봇 ID, 저장소, 오너, 결과 폴더를 읽습니다(`nhctl config show`). self-update가 설정을 바꿀 수 있으므로 그 뒤에 한 번만 읽습니다.
3. `nhctl --agent <operator-id> board sync --json`
4. 결과를 `<hourly-dir>`에 씁니다(`self-update.json`과 `.err`, `board-sync.json`과 `.err`, `last-run`).
5. 다음 가운데 하나라도 해당하면 0으로 끝나 운영 봇을 깨웁니다. 아니면 1로 끝나고 이번 실행은 건너뜁니다.
   - self-update나 board sync가 실패했거나, 충돌이나 확인할 것이 있습니다.
   - sync가 라벨이나 이슈를 바꿨습니다(오너가 보드에서 카드를 옮긴 경우).
   - 아직 답하지 않은 것으로 보이는 오너 댓글이 열린 이슈에 있습니다. sync가 쓴 댓글을 빼고 마지막 댓글이 오너의 것이거나, 마지막 댓글이 달린 뒤에 오너가 자기 댓글을 고친 경우입니다. 쓰거나
     고친 지 10분이 안 된 댓글은 세지 않습니다.
   - 아직 아무도 보내거나 받지 않은 Ready 작업 요청이 있습니다(`nh_hourly_attention.py --requests`).
   - 운영 봇이 아직 다듬지 않은 Draft 작업 요청이 있습니다(`nh_hourly_attention.py --drafts`).
   - `update.automatic: false`일 때, 오너에게 아직 알리지 않은 도구의 새 버전이 있습니다(`nh_hourly_attention.py --new-version`). 봇은 오너에게 알리고, 다음 실행에서 그 메시지가 남아 있는지 확인한 뒤
     `--told <commit>`으로 표시합니다. 그 뒤에는 같은 버전 때문에 봇을 깨우지 않습니다([operations.md](operations.md#도구의-자동-갱신)).

설정을 읽지 못하거나 결과 폴더를 쓸 수 없으면(다른 저장소의 폴더이거나 절대 경로가 아님) sync를 하지 않고 2로 끝납니다. 이때 결과 폴더의 파일은 지난 점검의 것이거나 일부만 새것이므로
쓰지 않습니다. `nh_watch_precheck.py`가 이유와 실패한 self-update의 출력을 `error.txt`에 남기고 운영 봇을 깨웁니다.

스크립트는 아래 환경 변수를 설정보다 먼저 씁니다. nhctl과 자동화의 프롬프트에는 적용되지 않으므로 시험할 때만 씁니다. 값을 계속 바꿔 쓰려면 설정을 고치고 프롬프트를 다시
만듭니다.

| 환경 변수 | 뜻 | 없으면 |
| --- | --- | --- |
| `NH_NHCTL` | nhctl의 경로 | `~/.local/bin/nhctl` |
| `NH_OPERATOR_AGENT` | 운영 봇의 Agent ID | `operator.agent_id` |
| `NH_HOURLY_DIR` | 결과 폴더 | `paths.hourly_dir`, 이것도 없으면 `<state_dir>/operator-hourly` |
| `NH_OWNER` | 오너의 로그인 | `owner` |
| `NH_PYTHON` | 1시간 점검에서 `nh_hourly_attention.py`를 실행할 Python | `/usr/bin/python3` |

결과 폴더는 nhctl이 board sync의 비교 기준을 두는 폴더(`paths.state_dir`, `NHCTL_STATE_DIR`)와 다릅니다. 섞어 쓰면 비교 기준이 옮겨지므로 주의합니다. 이슈 저장소와, 댓글의 표시를 인정할 App은 환경 변수로 바꿀 수
없습니다. 다른 저장소로 시험하려면 `NHCTL_INSTANCE_DIR`로 다른 인스턴스 폴더를 고릅니다.

감시 스크립트도 `NH_NHCTL`과 `NH_OPERATOR_AGENT`를 씁니다. `NH_WATCH_DIR`은 상태 폴더를, `NH_<설정 키>`는 그 설정을 대신합니다(예: `NH_WATCH_REQUEST_STALE_DAYS`). 상태를 복사해
시험할 때는 `NH_WATCH_DIR`을 씁니다.

## 답을 기다리는 세션(선택)

프로젝트 에이전트가 세션에서 오너에게 묻고 오래 기다리면, 이 감시가 그 질문을 이슈로 등록하게 합니다. 무엇을 볼지는 Registry가 정합니다. 등록된 워크스페이스가 있는 에이전트의 프로젝트마다
`orca.repo`에 적힌 저장소의 워크스페이스를 모두 봅니다. `orca.repo`가 없으면 등록한 폴더와 그 아래만 봅니다. 전역 지침([setup.md의 7단계](setup.md#7-에이전트-규칙))의 규칙과 같은 시간을 씁니다.
`watch.agent_wait.idle_minutes`를 바꾸면 전역 지침의 needs-human 절도 다시 만듭니다.

감시는 질문을 표현으로 찾습니다(`watch.agent_wait.question_pattern`). 모든 표현을 담을 수는 없으므로, 이 감시는 에이전트가 답을 못 받은 질문을 직접 등록한다는 규칙을 보완할 뿐 대신하지 않습니다.

마지막 메시지에서 물은 것이 모두 이미 열린 Needs Human 이슈에 있으면 운영 봇을 깨우지 않습니다. 다음 두 경우만 확실한 것으로 봅니다.

- 그 이슈에서 답해 달라거나 그곳에서 답을 기다린다는 말
- 이슈의 제목, 또는 양식의 질문이나 실행 칸에 따로 적힌 질문과 글자와 링크까지 같은 문장(제목 줄이 없는 이슈라면 본문에 질문만 적혀 있어야 합니다). 물음표로 끝나는 질문만 나열한 목록이면 항목을
  하나씩 비교합니다. 문장은 한국어는 15자, 영어는 40자 이상이어야 합니다. "계속할까요?"처럼 짧은 질문은 무엇을 묻는지 알 수 없기 때문입니다. 두 언어를 섞어 쓴 문장에는 글자가 더 많은 쪽의 기준을 씁니다

이슈가 같은 것을 묻고 있어도 다른 말로 쓴 질문이면 봇을 깨웁니다. 예를 들어 제목이 "PR #12 머지"인 Approval이 열려 있어도 "PR #12를 머지할까요?"는 등록된 질문으로 보지 않습니다. 그 Approval이 다른 브랜치나 시험,
나중에 할 머지를 묻는 것일 수 있기 때문입니다. 봇이 이슈를 읽고 더 등록할 것이 있는지 판단합니다.

나머지 문장은 그 이슈나 이슈에 적힌 PR의 링크이거나, 그 이슈에 무엇을 등록했다는 말이거나, "검증을 마쳤습니다."처럼 작업이 끝났다고 알리는 정해진 문장이어야 합니다. 끝났다는 문장은 질문이나 그 이슈에서 답해 달라는 말과 다른 문단에 있어야 합니다. 질문과 함께 적은 PR 링크는 이슈의 질문이
다루는 PR 하나와 같을 때만 인정하고, 그 PR의 댓글이나 커밋 하나를 가리키는 링크는 인정하지 않습니다. 다른 문장이 하나라도 있거나 이슈를 읽지 못하면 봇을 깨웁니다. 그래서 마지막 메시지가 길면 거의 언제나 봇을 깨웁니다. 봇을 깨우지 않은 세션은 `<watch-dir>/agent-wait/covered.json`에 있습니다. 이슈가 닫힌 뒤에도 Orca의 목록에 같은 메시지로 쉬고 있는 세션이 있으면 봇을 깨웁니다.

Orca가 채팅으로 여는 세션은 `orca worktree ps`가 마지막 메시지의 앞 200자만 보여 줍니다. 그럴 때는 `orca agent read`로 메시지 전체를 읽습니다. 읽지 못하면 빠진 부분에 질문이 있을 수 있으므로 그 세션마다 봇을 한 번 깨웁니다.

```bash
nhctl config render "$T/nh-agent-wait-prompt.md" --set ITEM="<항목>" \
  --set INSTANCE_RULES="No extra rules for this instance." > <instance-dir>/tmp/nh-agent-wait-prompt.md
orca automations create --bot "<bot>" --name "needs-human 답 대기 점검" \
  --trigger "5,15,25,35,45,55 * * * *" --timezone <IANA 시간대> \
  --precheck "/usr/bin/python3 -I $S/nh_watch_precheck.py --name agent-wait --budget 90 agent-wait" \
  --precheck-timeout 120 --runs-in chat --results-to chat \
  --prompt "$(cat <instance-dir>/tmp/nh-agent-wait-prompt.md)" --json
```

## 프로젝트 이슈의 변경(선택)

진행 중인 작업의 이슈가 바뀌면(요구 사항, 상태, 새 댓글) 그 작업을 하는 세션에 알립니다. 저장소를 등록하면 새 이슈와 머지된 PR도 봅니다. 오너의 `gh` 로그인으로 읽기만 하고 아무것도 쓰지
않습니다. 아래의 "새 이슈"와 "업스트림의 수정"도 이 자동화를 씁니다.

```bash
/usr/bin/python3 -I "$S/nh_issue_watch.py" add <저장소> <번호> [<항목 번호> ["<메모>"]]
/usr/bin/python3 -I "$S/nh_issue_watch.py" add-repo <저장소> [<항목 번호> ["<메모>"]]

nhctl config render "$T/nh-issue-watch-prompt.md" \
  --set INSTANCE_RULES="No extra rules for this instance." > <instance-dir>/tmp/nh-issue-watch-prompt.md
orca automations create --bot "<bot>" --name "프로젝트 이슈 변경 점검" \
  --trigger "10,40 * * * *" --timezone <IANA 시간대> \
  --precheck "/usr/bin/python3 -I $S/nh_watch_precheck.py --name issue --budget 90 issue" \
  --precheck-timeout 120 --runs-in chat --results-to chat \
  --prompt "$(cat <instance-dir>/tmp/nh-issue-watch-prompt.md)" --json
```

- 메모에는 예를 들어 이 이슈를 맡은 세션을 적습니다. 항목 번호 없이 메모만 주려면 번호 자리에 `""`를 씁니다.
- 업스트림의 릴리스나 고정한 리비전을 기다리는 프로젝트가 있으면 precheck에 `--name issue --budget 150 issue upstream`을 쓰고 `--precheck-timeout`을 180으로 둡니다. 저장소 하나의
  이슈를 읽는 데 90초까지 걸릴 수 있어서, `--budget`이 90이면 `upstream`에 쓸 시간이 남지 않습니다.
- 이미 등록한 이슈에 `add`를 다시 실행하면 항목 번호와 메모만 바뀝니다. 아직 알리지 않은 변경은 다음 점검이 알립니다.
- 두 자동화의 시각은 1시간 점검(0분)과 다르게 둡니다. 1시간 점검의 self-update가 스크립트를 바꾸는 동안 감시가 돌지 않게 하려는 것입니다.
- `INSTANCE_RULES`에는 이 인스턴스에만 필요한 규칙을 넣습니다. 길면 인스턴스 폴더의 `config/prompts/`에 파일로 두고 `$(cat ...)`으로 넘깁니다. 없으면 위와 같이 없다고 적습니다.

## 새 이슈(선택)

프로젝트 저장소에 새 이슈가 올라오면 바로 처리합니다. 어디까지 할지는 `registry/projects.yaml`의 `new_issues`로 저장소마다 정합니다.

| `new_issues` | 하는 일 |
| --- | --- |
| `report`(기본) | 오너에게 한 줄로 알리기만 합니다 |
| `pr` | 오너에게 묻지 않고 프로젝트의 조율 세션(`coordinator`)에 넘깁니다. 조율 세션은 PR을 만드는 데까지 진행합니다. 오너의 결정이 먼저 필요한 이슈면 시작하기 전에 묻습니다. 머지와 배포에는 여전히 승인이 필요합니다 |

저장소마다 정한 값은 `nhctl projects`로 봅니다.

```bash
nhctl config render "$T/nh-new-issue-prompt.md" > <instance-dir>/tmp/nh-new-issue-prompt.md
orca automations create --bot "<bot>" --name "새 이슈" \
  --on "github.issue_opened in=<org>/<저장소>,<org>/<다른 저장소>" \
  --runs-in chat --results-to chat \
  --prompt "$(cat <instance-dir>/tmp/nh-new-issue-prompt.md)" --json
```

- Orca의 GitHub 앱을 설치한 저장소만 볼 수 있습니다([setup.md의 8단계](setup.md#8-orca-연결)). 자동화 하나로 여러 프로젝트의 저장소를 봅니다. 업스트림으로 등록한 저장소는 뺍니다.
- 오너 계정으로 연 이슈는 이벤트를 만들지 않습니다. 에이전트 세션이 그 계정으로 이슈를 많이 열기 때문에, 프롬프트도 그런 이슈는 넘기지 않습니다.
- `--runs-in chat --results-to chat`을 꼭 적습니다. 적지 않으면 이벤트로 시작한 자동화가 GitHub 이슈에 댓글로 답할 수 있습니다.
- `pr`을 쓰면 위의 프로젝트 이슈 변경 감시도 켭니다. 넘긴 이슈를 그 감시에 더해, 요구 사항이나 댓글이 바뀌면 맡은 세션이 알게 합니다.
- 처리 순서와 넘기지 않는 이슈(닫힘, 중복, 이미 진행 중, 다른 사람에게 배정됨)는 스킬 `needs-human-operator`의 `references/new-issues.md`에 있습니다.

## 업스트림의 수정(선택)

프로젝트가 다른 저장소의 수정을 기다릴 때, 수정이 들어오면 기다리던 작업을 바로 이어 가게 합니다. 저장소는 `registry/projects.yaml`의 `upstreams`에 적습니다(["프로젝트 추가하기"](operations.md#프로젝트-추가하기)).

| `fixed_when` | 고쳐졌다고 보는 때 | 아는 방법 |
| --- | --- | --- |
| `pr_merged`(기본) | 제품을 바꾼 PR이 머지됨 | GitHub 이벤트. 놓친 것은 `issue` 감시가 찾습니다 |
| `issue_completed`(기본) | 이슈가 completed로 닫힘 | GitHub 이벤트. 놓친 것은 `issue` 감시가 찾습니다 |
| `release` | 공개된 릴리스에 기다리던 커밋이 들어 있음 | `upstream` 감시. 릴리스를 준비하거나 기록하는 PR의 이벤트가 있으면 그 PR이 머지된 직후에도 확인합니다 |
| `pin_changed` | 기본 브랜치에서 고정한 리비전(`pin`)이 바뀜 | `upstream` 감시. 머지 이벤트가 있으면 그 직후에도 확인합니다 |

Orca에는 GitHub 릴리스 이벤트가 없습니다(`orca automations trigger-options`). 그래서 `release`와 `pin_changed`는 정기 점검에 기대고, 늦어도 점검 간격(위 예에서는 30분) 안에 알게 됩니다.

```bash
nhctl config render "$T/nh-upstream-prompt.md" > <instance-dir>/tmp/nh-upstream-prompt.md
orca automations create --bot "<bot>" --name "업스트림 수정" \
  --on "github.pr_merged in=<org>/<engine>" \
  --on "github.issue_opened in=<org>/<engine>" \
  --on "github.issue_closed in=<org>/<engine>" \
  --on "github.comment in=<org>/<engine>" \
  --on 'github.pr_merged in=<org>/<릴리스를 보는 저장소> contains="release"' \
  --runs-in chat --results-to chat \
  --prompt "$(cat <instance-dir>/tmp/nh-upstream-prompt.md)" --json

/usr/bin/python3 -I "$S/nh_issue_watch.py" add-repo <org>/<engine>
/usr/bin/python3 -I "$S/nh_upstream_watch.py" check
/usr/bin/python3 -I "$S/nh_upstream_watch.py" add <프로젝트> <org>/<릴리스를 보는 저장소> "<기다리는 작업>" --commit <SHA> --item <항목 번호>
```

- `add-repo`는 이벤트가 놓친 PR과 이슈를 찾게 합니다. `check`는 지금의 릴리스와 고정한 리비전을 비교 기준으로 저장합니다. `add`는 프로젝트의 작업이 기다리는 커밋을 등록합니다.

- `release`나 `pin_changed`를 쓰면 위의 프로젝트 이슈 변경 감시의 precheck에 `upstream`을 더합니다.
- `contains="release"`는 릴리스를 PR로 준비하거나 기록하는 저장소에만 씁니다. 그 저장소의 PR 제목에 들어가는 말로 바꿉니다.
- 지금 무엇을 기다리는지는 `<watch-dir>/upstream/`에 있습니다. 운영 봇이 `add`와 `remove`로 고치고, 그때마다 프롬프트나 Registry를 바꾸지는 않습니다. `list`로 봅니다. 기다리는 작업과 함께, 수정이
  들어오면 무엇을 해 달라고 할지도 적어 둡니다.
- 운영 봇은 업스트림 저장소에 댓글을 달거나, 라벨을 붙이거나, 닫거나, 고치거나, 무엇을 게시하지 않습니다. 그 저장소의 작업을 시작하지도 않습니다. 이 규칙은 설정으로 바꿀 수 없습니다.
- 처리 순서는 스킬 `needs-human-operator`의 `references/upstreams.md`에 있습니다.
