<!-- Translated from docs/manual/en/operations.md, SHA-256 54875c1677662f5c37764b291aa9c5f6adde201a5e1abd81edf48d399e1359f8 -->

# needs-human 운영하기

설치한 뒤에 필요한 일입니다. 갱신, 프로젝트 추가, 문제 해결, 지우는 방법이 있습니다. 전체 문서는 [문서 목록](../../../README.ko.md#문서)에, 자리표시자(`<...>`)의 뜻은 [setup.md](setup.md#자리표시자와-설정)에 있습니다.

## 갱신

- **운영 봇이 있으면** 직접 할 일이 없습니다. 1시간 점검이 `nhctl self-update --automatic`을 실행해 도구 폴더를 `release` 브랜치의 새 버전으로, 인스턴스 폴더를 `main`으로 갱신합니다. 봇은 두 저장소 가운데 하나에서 머지를 확인한 직후에도 실행합니다.
  바뀐 내용을 먼저 보고 싶으면 [도구의 자동 갱신](#도구의-자동-갱신)을 끕니다.
- **운영 봇이 없으면** `nhctl self-update`를 가끔 직접 실행합니다. 폴더가 뒤처져 있으면 다른 명령이 stderr에 한 줄로 알려 줍니다.
- 스킬 링크가 도구 폴더를 가리키므로 스킬도 함께 갱신됩니다.
- 갱신한 뒤 `nhctl setup status`를 실행하면 프롬프트, 이슈 양식, 전역 지침의 절이 달라졌는지 알 수 있습니다. 이 셋은 복사해 둔 것이라 갱신해도 저절로 바뀌지 않습니다.

갱신이 거절되는 경우와 명령의 자세한 동작은 [commands.md의 "갱신"](commands.md#갱신)에 있습니다.

### 도구의 자동 갱신

운영 봇이 있으면 도구의 새 버전을 언제 적용할지 고를 수 있습니다.

| `update.automatic` | 동작 |
| --- | --- |
| `true`(기본값, 추천) | 1시간 점검이 도구 폴더를 갱신합니다. 수정이 바로 적용되지만, 이 저장소의 새 코드가 확인하기 전에 이 Mac에서 실행됩니다 |
| `false` | 도구 폴더를 그대로 둡니다. 새 버전이 나올 때마다 운영 봇이 한 번 알려 줍니다. 바뀐 내용을 먼저 볼 수 있지만, 수정도 늦게 적용됩니다 |

```bash
nhctl setup plan settings --set update.automatic=false
```

출력된 `apply` 줄을 실행하고 `nhctl setup status`를 봅니다. 1시간 점검의 프롬프트와 전역 지침의 절에 도구를 갱신하는 방법이 적혀 있으므로 `automations`와 `rules` 단계를 다시 합니다.
`--set update.automatic=true`로 되돌릴 때도 같습니다.

`false`이면:

- 바뀐 내용을 보는 명령은 봇이 알려 줍니다: `git -C <tool-dir> log HEAD..<commit>`. 갱신하려면 봇에게 말합니다. 봇은 알려 준 바로 그 버전을 설치합니다. `nhctl self-update`를 직접 실행해도 됩니다. 이때는 설정과 관계없이 가장 새 버전으로 갱신합니다.
- 인스턴스 폴더는 그대로 자동으로 갱신합니다. 자기 설정과 Registry, 양식만 들어 있기 때문입니다.
- 설정 파일이 없거나 값이 잘못돼 설정을 확인할 수 없으면, 1시간 점검은 도구를 갱신하지 않고 실패로 알립니다.
- 갱신을 기다리는 새 버전이 있어도 실패가 아닙니다. `nhctl setup health`도 정상으로 봅니다.

## 프로젝트 추가하기

에이전트가 하나인 프로젝트라면 `nhctl setup plan project`가 1, 2, 3, 5번을, `plan forms`가 4번을, `plan rules`가 6번을 합니다([install.md의 "나중에 바꾸기"](install.md#나중에-바꾸기)). 7번과 8번, 그리고 표에 있는 옵션은 직접 합니다.

손으로 할 때는 이슈 저장소를 따로 clone한 폴더나 인스턴스 폴더의 새 브랜치에서 아래 파일을 고칩니다. nhctl은 인스턴스 폴더에 지금 있는 파일을 그대로 읽습니다. 따로 clone한 폴더에서 고칠 때는
작업할 터미널에서 먼저 `export NHCTL_INSTANCE_DIR=<그 폴더의 절대 경로>`를 실행합니다. 그러면 아래의 확인 명령과 [setup.md 5단계](setup.md#이슈-양식-만들기)의 명령이 그 폴더를 읽습니다. 양식도 그 폴더에 써야 하므로 5단계의 `<instance-dir>`에
그 경로를 씁니다. 끝나면 `unset NHCTL_INSTANCE_DIR`을 실행합니다.

1. `registry/projects.yaml`에 프로젝트를 추가합니다. 키, 라벨, 보드 옵션, 조율 세션(`coordinator`), 저장소, `write_back`(오너가 요청할 때 결론을 쓸 저장소와 쓰는 에이전트), Orca 저장소와 워크스페이스 경로를 적습니다.
   필요하면 아래 옵션을 더합니다. 적지 않으면 기본값을 씁니다. 값이 틀리면 nhctl이 멈추고 이유를 알립니다. `nhctl projects`로 결과를 봅니다.

   | 옵션 | 뜻 | 기본값 |
   | --- | --- | --- |
   | `repositories[].new_issues` | 묻지 않고 새 이슈를 어디까지 진행할지(`report`, `pr`). ["새 이슈"](watches.md#새-이슈선택)를 봅니다 | `report` |
   | `repositories[].merge_audit_authors` | 머지 감사(머지된 PR에 승인 기록이 있는지 운영 봇이 확인하는 일, 8번)가 볼 PR을 올린 GitHub 로그인. 다른 사람들이 자기 PR을 직접 머지하는 저장소에서, 승인 기록이 필요한 계정만 적습니다. 사람 계정만 받습니다. 실제로 있는 계정인지는 확인하지 않습니다 | 모든 PR |
   | `repositories[].merge_audit_exceptions` | 승인 기록 없이 머지됐어도 머지 감사가 알리지 않을 PR. 바뀐 파일(`paths`, `except_paths`)과 조건(`condition`)을 적습니다. 머지할 권한을 주는 것은 아닙니다 | 없음 |
   | `upstreams[]` | 프로젝트가 수정을 기다리는 저장소와, 무엇을 고쳐진 것으로 볼지. ["업스트림의 수정"](watches.md#업스트림의-수정선택)을 봅니다 | 없음 |

2. `registry/agents.yaml`에 에이전트를 추가합니다. ID `<key>:<engine>:<role>`, 에이전트가 맡은 일 한 줄(`description`, 운영 봇이 작업 요청을 받을 에이전트를 고를 때 읽습니다), 워크스페이스 키, 터미널 제목,
   권한(`[create, comment, edit, accept, triage, resolve, relay]`)을 적습니다. 세션 하나를 `coordinator`와 `write_back.writer`로 정합니다. 세션이 하나뿐인 프로젝트는 그 세션이 둘을 다 맡으므로 세션을 더 만들
   필요가 없습니다.
3. 라벨 `project:<key>`를 만듭니다([setup.md 2단계](setup.md#라벨)의 명령). 보드의 웹 페이지에서 Project 필드에 옵션을 더합니다. 옵션 이름은 프로젝트의 `board_option` 값, 곧 `project:`를 뺀 `<key>`입니다.
4. 이슈 양식을 다시 만듭니다([setup.md 5단계의 "이슈 양식 만들기"](setup.md#이슈-양식-만들기). 끝에 있는 커밋은 하지 않습니다. 5번에서 함께 커밋합니다). `nhctl config check`가 양식의 선택지를 Registry와 비교합니다.
5. 이 변경을 이슈 저장소에 PR로 올려 머지합니다. 그 뒤 운영 봇이 `nhctl self-update --automatic`을 실행합니다. 인스턴스 폴더의 브랜치에서 고쳤으면 먼저 `main`으로
   되돌립니다. 다른 브랜치에 있는 폴더는 self-update가 거절합니다.
6. 전역 지침에서 needs-human 절의 적용 대상에 프로젝트를 더합니다.
7. 조율 세션에 메시지를 보냅니다(`orca orchestration send --to <터미널 핸들> --type handoff --subject "<제목>" --body-file <파일>`). 넣을 내용:
   - 전역 지침의 needs-human 절, 스킬 `needs-human-agent`, 도구 폴더의 `docs/manual/ko/commands.md`를 읽는다.
   - 워크스페이스에서 `nhctl whoami`가 자기 Agent ID를 출력하는지 확인한다.
   - 이슈 저장소에는 `nhctl`로만 쓴다. 프로젝트 저장소에는 지금처럼 `gh`를 쓴다.
   - 오너가 골라야 하는 것은 Decision으로, 실행 허락은 Approval로 등록한다. PR이 오너의 ready 전환이나 머지만 기다리면(리뷰와 checks가 끝남) 그 PR을 만든 세션이 곧바로 Approval을 등록한다. 본문에는 PR의 전체 링크
     (`https://github.com/<org>/<repo>/pull/<number>`), 구현한 결정, checks와 리뷰 결과, 위험을 적는다. 판단 요청의 요약에도 전체 링크를 적는다. `#<번호>`만 쓰면 이슈 저장소의 이슈를 가리키기 때문이다. 구현한 결정은
     `--related`로 잇는다.
   - 오너가 승인하면 relay로 기록한다. 머지는 PR을 만든 에이전트가 한다. 머지 직전에 `nhctl decision show`로 승인을 확인하고(8번), 최신 main을 반영하고, 충돌을 풀고, checks가 통과하기를 기다린다. 이렇게 생긴 커밋은 승인 범위에 들어가며 이슈에 적어 둔다. 동작이
     달라지면 다시 승인을 받는다. 머지한 뒤 PR의 전체 링크와 머지 커밋을 이슈에 남긴다. 승인 기록 없이는 머지하지 않는다.
   - 아직 오너의 답을 기다리는 질문을 이슈 저장소로 옮기고, 프로젝트의 다른 세션에도 알린다(스킬의 `references/coordinator.md`).
   - 어떤 이슈를 만들었는지, 무엇을 왜 옮기지 않았는지, 막힌 것이 있는지 `orca orchestration reply`로 알린다.
8. 승인된 PR의 머지: 이슈 저장소에서 승인되어 Decided로 닫힌 Approval에 한해, 오너는 ready 전환과 머지를 그 PR을 만든 에이전트에게 맡깁니다. needs-human 절의 원본에 이 위임과 머지 전에 확인할 것이 들어 있습니다. `nhctl decision show`에서
   이슈가 Decided로 닫혀 있고, 지금 유효한 기록이 이 승인이고, 승인을 바꾸거나 멈추게 하는 더 늦은 오너 댓글이 없어야 합니다. PR은 이슈에 적힌 PR과 같아야 하고 checks가 통과해야 합니다. 모든 에이전트에게 머지를 허용하는 권한 규칙은 쓰지 않습니다. 운영 봇은 머지된 PR마다 승인된 Approval이 있는지 확인합니다(스킬 `needs-human-operator`의
   `references/owner-actions.md`에 있는 "Merge audit"). 다른 사람과 함께 쓰는 저장소에서는 `merge_audit_authors`로 볼 계정을 정합니다. 승인이 필요 없는 PR이 있으면 `merge_audit_exceptions`에 범위를 좁게 적습니다.

확인: 모든 워크스페이스에서 `nhctl whoami`가 맞는 Agent ID를 출력하고, 옮긴 이슈가 보드의 Needs me 뷰에 보입니다.

## 문제 해결

| 증상 | 확인할 것과 할 일 |
| --- | --- |
| 오너가 댓글을 달았는데 실행이 시작되지 않는다 | App의 Advanced → Recent Deliveries에서 전송과 응답 코드를 봅니다. 전송이 없으면 webhook이 Active인지, URL과 Subscribe to events의 이벤트가 맞는지 확인합니다. 응답이 200인데 실행이 없으면 `orca webhooks check --hook <훅 ID>`로 호출이 `where=` 필터(보낸 사람의 로그인, 저장소 이름, 이벤트 헤더)에 맞았는지 봅니다. 원인을 고친 뒤 Redeliver로 이벤트를 다시 보냅니다. 1시간 점검도 놓친 댓글을 찾지만, 모두 찾지는 못합니다(["답을 전달하지 못할 때"](how-it-works.md#답을-전달하지-못할-때)). |
| Orca의 GitHub 이벤트가 오너의 행동으로 시작되지 않는다 | Orca가 원래 그렇게 동작합니다. 오너의 행동은 App의 webhook으로 받습니다([setup.md의 8단계와 9단계](setup.md#8-orca-연결)). |
| `nhctl self-update`가 거절한다 | `--json` 출력의 `checkouts`(1시간 점검은 `<hourly-dir>/self-update.json`)에 폴더와 `reason`이 있습니다. 정해진 브랜치(도구는 `release`, 인스턴스는 `main`)가 아니거나, git에 있는 파일이 바뀌었거나, fast-forward할 수 없거나, git이 그 폴더를 다른 저장소의 일부로 보는 경우입니다. 운영 봇은 로컬 변경을 지우거나 되돌리지 않고 오너에게 알립니다. |
| Claude Code의 자동 권한 검사가 전달받은 결정을 거절한다 | auto 모드는 다른 에이전트가 전한 오너의 결정을 오너의 지시로 보지 않습니다. 우회하거나 다른 에이전트에게 넘기지 않습니다. 오너가 그 세션에서 직접 지시합니다. 허용 규칙을 더해 검사를 약하게 만들지 않습니다. 승인된 PR의 머지는 ["프로젝트 추가하기"](#프로젝트-추가하기)의 8번을 봅니다. |
| webhook 주소가 바뀌었다(자동화를 다시 만들었거나 키를 교체함) | 카드의 Copy URL로 새 주소를 복사해 App의 webhook 설정에 넣고 저장합니다. Recent Deliveries의 Redeliver나 시험 댓글로 응답이 200인지 확인합니다. 그동안 실패한 이벤트도 Redeliver로 다시 보냅니다. |
| 운영 봇이 `error.txt` 때문에 깨어난다 | 끝나지 못한 감시가 있습니다. `<watch-dir>/<감시>/error.txt`의 종료 코드와 출력을 봅니다. "the time limit was exceeded"면 [setup.md 10단계](setup.md#1시간-점검)의 `--budget`을 봅니다. "The lock was not free"면 다른 실행과 겹친 것이고 다음 점검이 다시 합니다. "Could not read the state file"이면 거기 적힌 파일의 권한이나 내용을 고칩니다. 비교 기준과 아직 꺼내지 않은 결과를 덮어쓰지 않으려고 그 감시만 멈춘 것입니다. `precheck/<자동화>/error.txt`가 있으면 `nhctl config show`가 되는지 확인하고 자동화의 precheck 명령을 봅니다. 감시가 다시 정상으로 끝나면 파일은 지워집니다. |
| `nh_hourly_attention.py --list`가 `-1`을 출력한다 | GitHub이나 설정을 읽지 못했습니다. `gh auth status`, 네트워크, `nhctl config show`를 확인합니다. 이때 precheck는 운영 봇을 깨웁니다. |
| nhctl이 인스턴스 폴더를 찾지 못한다 | `nhctl setup status`가 어느 폴더를 보는지, 거기서 무엇이 남았는지 알려 줍니다. `~/.config/needs-human/instance`에 인스턴스 폴더의 절대 경로를 적습니다. |
| `nhctl setup`의 단계가 멈추거나, 상태가 `blocked`나 `unknown`이다 | 무엇을 찾았고 무엇을 해야 하는지 함께 나옵니다. 자주 있는 경우는 [install.md의 "단계가 멈출 때"](install.md#단계가-멈출-때)에 있습니다. 이미 한 일은 그대로 남고, 같은 단계를 다시 실행하면 거기서 이어집니다. |
| 저장소가 있는데도 명령이 404로 실패한다 | App이 그 저장소를 보지 못합니다. 설치 페이지를 엽니다(주소는 `nhctl setup status installation`에 나옵니다). Repository access에 이슈 저장소가 선택돼 있어야 합니다. 바꿨으면 **Save**를 누릅니다. 누르지 않으면 바뀌지 않습니다. App이 다른 저장소에서도 쓰이고 있으면 그 저장소를 빼지 않습니다. 할 일은 [install.md의 4단계](install.md#4-github-app)에 있습니다. |
| nhctl이 어떤 환경 변수가 "is no longer used"라며 멈춘다 | 이전 버전에서 쓰던 이름입니다. 그 변수를 지우고 메시지가 알려 주는 변수를 씁니다. 자동화의 precheck는 이 말을 stderr에만 쓰고, 이때는 점검이 하나도 실행되지 않은 것입니다. 다른 프로그램이 그 변수를 써야 하면 precheck 명령 앞에 `env -u <변수>`를 붙입니다. |
| 명령이 "is not an issue of this repository"라며 번호를 거절한다 | 번호에 다른 저장소의 이름이 붙어 있습니다. 옮겨 온 이슈면 이슈 저장소에서 새 번호를 찾습니다. |
| 명령이 `HTTP 301`로 실패한다 | GitHub가 다른 주소로 넘긴 것입니다. 저장소 이름이 바뀌었거나 이슈를 다른 저장소로 옮긴 경우입니다. nhctl은 따라가지 않습니다. 설정 `repository`와 이슈 번호를 확인합니다. `decision relay`를 하던 중이었으면 이슈의 댓글을 확인한 뒤 `nhctl decision resume`으로 기록을 마칩니다. |
| nhctl이 "Instance settings ...: fill in ..."이나 "... is missing"이라며 멈춘다 | `config/instance.yaml`에 자리표시자(`<...>`)가 남아 있거나 키가 없습니다. 알려 준 키를 채우고 `nhctl config show`로 확인합니다. |
| nhctl이 "The default Python does not work"라고 알린다 | 메시지에 적힌 다른 Python으로 명령을 실행한 것입니다. 메시지의 `How to repair it:`대로 고치면 사라집니다. 그때까지는 명령마다 Python을 다시 찾느라 조금 느립니다. |
| nhctl이 "No usable Python interpreter found."나 "The interpreter specified by NHCTL_PYTHON does not work, ..."라며 멈춘다 | 확인한 Python마다 이유가 나옵니다. `<tool-dir>/install.sh`를 실행하거나, 패키지가 있는 Python을 `NHCTL_PYTHON`에 적습니다. |
| 기본 Python의 라이브러리나 실행 파일이 망가져 nhctl이 그 오류로 멈춘다 | nhctl은 이미 시작한 Python이 왜 끝났는지 알 수 없어 다른 Python을 찾지 않습니다. 그 Python을 다시 설치합니다. 그때까지는 `NHCTL_PYTHON`에 다른 Python을 적습니다. |
| 폴더가 "is the state folder of ..., so it is not used for ..."(또는 "is the result folder of ...")라며 nhctl이나 스크립트가 멈춘다 | 다른 이슈 저장소가 쓰는 폴더입니다. 인스턴스 설정의 `paths.state_dir`(정했으면 `paths.hourly_dir`, `paths.watch_dir`도)을 다른 폴더로 바꿉니다. 저장소 이름만 바꾼 것이면 그 폴더의 `repository.txt`에 새 이름을 적습니다. |
| 1시간 점검이 운영 봇을 깨웠는데 `<hourly-dir>`에 지난 점검의 결과가 있다 | precheck가 설정을 읽지 못했거나 결과 폴더를 쓸 수 없어 board sync를 하지 않았습니다. `<watch-dir>/hourly/error.txt`를 따릅니다. 그 파일이 없으면 설정을 읽지 못한 것입니다. `nhctl config check`가 문제를 알려 줍니다. |
| 명령이 ID를 "is a former ID"라고 알린다 | `registry/agents.yaml`의 `aliases`에 있는 예전 ID라 그대로 동작합니다. 메시지의 `Use` 뒤에 나온 ID를 `--agent`에 쓰면 알림이 사라집니다. 운영 봇의 ID이면 자동화의 프롬프트를 다시 만듭니다([setup.md의 9단계와 10단계](setup.md#9-webhook), [선택 감시](watches.md)). |
| 보드와 라벨이 다르다 | `nhctl --agent <operator-id> board sync --dry-run`으로 무엇이 바뀌는지, 보드와 라벨 가운데 어느 쪽이 바뀌는지 봅니다. 맞으면 `board sync`를 실행합니다. |

## needs-human 지우기

1. nhctl을 쓸 수 있을 때, 이 설치에 속한 것을 적어 둡니다.
   - `nhctl setup status webhook`과 `nhctl setup status automations`에 자동화의 ID가 나옵니다. 설정에 `operator.bot`이 있을 때만 나옵니다. 손으로 만든 선택 자동화([watches.md](watches.md))는 이 목록에 없습니다. 전체는 `orca automations list`로 봅니다.
   - `nhctl config show`에 `paths.state_dir`, `paths.hourly_dir`, `paths.watch_dir` 폴더, Keychain 항목의 서비스 이름과 계정(`github_app.keychain`), `paths.rules_files`의 파일이 나옵니다.
   - 다음 둘은 조건이 맞을 때만 이 설치의 것입니다. `~/.config/needs-human/instance` 파일은 `<instance-dir>`이 적혀 있을 때, `~/.local/bin/nhctl` 링크는 `<tool-dir>` 안을 가리킬 때입니다. 둘 다 확인합니다.
   - `~/.config/needs-human/setup.lock`은 이 사용자의 모든 설치가 함께 쓰는 파일이라 그대로 둡니다. 보통은 빈 파일이지만, 설치 명령을 쓰기 전부터 다른 용도로 있던 파일일 수도 있습니다.
   - 이 사용자에게 시험용 같은 다른 설치가 있으면 그 설정과 비교합니다. 둘이 함께 쓰는 폴더, Keychain 항목, 봇, 도구 폴더는 지우지 않습니다.
2. 적어 둔 ID의 자동화를 Orca에서 지우고, App의 webhook 설정을 지웁니다. 봇은 이 용도로만 만들었을 때만 지웁니다. 에이전트가 그 봇의 채팅에서 이 작업을 하고 있으면 봇은 맨 마지막에 지웁니다.
3. 전역 지침에서 `<repo>`의 needs-human 절을 뺍니다. `nhctl setup plan rules`로 넣은 절은 `<!-- needs-human rules: <repo> -->` 줄부터
   `<!-- end of needs-human rules: <repo> -->` 줄까지입니다. 스킬 링크를 지웁니다: `<tool-dir>/skills/install.sh --uninstall`([setup.md 6단계](setup.md#6-스킬-설치)에서 `--source`를
   줬으면 똑같이 줍니다)
4. App 설치를 지우고 App을 삭제합니다(GitHub Settings → Developer settings → GitHub Apps → Edit → Advanced). Keychain에서 키를 지웁니다:
   `security delete-generic-password -a <keychain-account> -s <keychain-item>`. 값은 1번에서 적은 것을 씁니다
5. 1번에서 확인한 것 가운데 이 설치만 쓰는 것을 전체 경로로 하나씩 지웁니다. 폴더 세 개, 파일, 링크, 도구 폴더입니다. 다른 파일도 있는 폴더를 골라 썼으면 needs-human의 파일만 지웁니다. 상태 폴더에는 `nhctl setup`의 기록과, 고치기 전
   전역 지침의 사본(`setup/backup`)도 있습니다.
6. 이슈 저장소와 보드에는 결정 기록이 있습니다. 그대로 두거나, 저장소를 보관(archive)하거나, GitHub에서 둘 다 지웁니다. 인스턴스 폴더는 이 저장소의 checkout일 뿐입니다. 지우기
   전에 이 폴더에만 있는 파일과 커밋이 있는지 `git status --ignored`(`tmp/`의 파일은 git이 무시합니다)와 `git log --branches --not --remotes`로 확인합니다.
