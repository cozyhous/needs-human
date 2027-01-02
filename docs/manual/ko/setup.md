<!-- Translated from docs/manual/en/setup.md, SHA-256 f1d8f45d8b828d071813cc290038be39963758b8c39065a877f32594d13c7745 -->

# needs-human 처음 구성하기

needs-human을 손으로 구성하는 순서입니다. 단계마다 확인 방법을 적었습니다. 이 문서의 11~14단계에 있던 내용은 다른 문서로 옮겼습니다. 제목은 남겨 두고 옮긴 곳을 적었습니다. 어떤 문서를 언제 보는지는
[문서 목록](../../../README.ko.md#문서)에 있습니다.

새로 설치할 때는 [install.md](install.md)부터 봅니다. 로그인, 동의, 비밀 값이 필요한 일을 뺀 1~10단계를 `install.sh`와 `nhctl setup`이 함께 진행합니다. 이 문서는 직접 하고 싶은 단계가 있을 때 봅니다. 두 방법을 섞어 써도
됩니다. `nhctl setup status`는 누가 만들었든 지금 있는 것을 보고, 손으로 만든 저장소, 보드, 봇, 자동화는 `nhctl setup adopt`로 이어받습니다.

- webhook URL, App 개인 키, 토큰은 이 문서나 이슈, 채팅, 파일 어디에도 적지 않습니다.
- 명령의 `<...>`는 자리표시자입니다. 아래 표의 값으로 바꿔 씁니다.

시작하기 전에 알아 둘 것:

- **오너**는 질문에 답하고 결정하는 사람입니다. 보통은 이 환경을 구성하는 본인입니다. **운영 봇**은 Orca에서 실행하는 봇입니다. 오너의 답을 알아채 에이전트에게 전달하고 보드를 맞춥니다.
- App 키를 macOS Keychain에 두므로 macOS만 지원합니다.
- 운영 봇과 자동화에는 Orca가 필요합니다. Orca가 없어도 nhctl로 등록하고 읽고 기록할 수 있지만, 자동으로 전달되지는 않습니다. 이때 건너뛸 것과 직접 할 일은 1단계의
  [Orca 없이 쓰기](#orca-없이-쓰기)에 있습니다.
- Orca의 GitHub 연결과 webhook은 Orca Cloud를 거칩니다. webhook 본문은 그곳에 최대 7일 동안 남을 수 있습니다.
- GitHub Free의 비공개 저장소에는 브랜치 보호와 ruleset이 없습니다. needs-human은 이 기능에 의존하지 않습니다.
- 조직에서는 App을 설치하거나 Orca를 연결할 때 관리자 승인이 필요할 수 있습니다. 보드는 개인 계정의 것이어도 되고 조직의 것이어도 됩니다. 어느 쪽이든 nhctl은 오너의 `gh` 로그인으로 씁니다.
  지금까지 nhctl은 개인 계정의 보드에서만 써 봤습니다.

## 자리표시자와 설정

폴더는 둘입니다. **도구 폴더**는 이 저장소의 checkout이고, **인스턴스 폴더**는 이슈를 두는 비공개 저장소(이슈 저장소)의
checkout입니다. 환경마다 다른 값은 모두 인스턴스 폴더에 두고, 도구 폴더의 파일은 고치지 않습니다.

값은 인스턴스 폴더의 `config/instance.yaml` 하나에 모읍니다.
2단계의 명령이 [templates/instance/config/instance.yaml](../../../templates/instance/config/instance.yaml)을 이 파일로 복사하면 거기에 채웁니다. 아래 단계에서
새로 얻는 값(보드 번호, App ID, Installation ID)은 얻는 즉시 채웁니다. nhctl과 스킬의 스크립트, 템플릿이 이 파일을 읽습니다.
자리표시자를 모두 채운 뒤에는(4단계 이후) `nhctl config show`로 값을 봅니다.

| 자리표시자 | 뜻 | `instance.yaml` 키 | 예 |
| --- | --- | --- | --- |
| `<owner>` | 오너의 GitHub 로그인 | `owner` | `alice` |
| `<repo>` | 이슈 저장소(`owner/name`). 이슈는 `<저장소 이름>#<번호>`로 적습니다 | `repository` | `alice/inbox` |
| `<board>` | `board.owner` 계정(보통은 오너)의 Projects 보드 번호 | `board.number` | `1` |
| `<app-slug>` | GitHub App 설정 페이지의 주소 `https://github.com/settings/apps/<app-slug>`에 나오는 이름(4단계) | `github_app.slug` | `alice-needs-human` |
| `<keychain-item>` | App 개인 키를 넣은 Keychain 항목 | `github_app.keychain.service` | `needs-human-app-key` |
| `<keychain-account>` | 이 Keychain 항목의 계정. 보통 오너입니다 | `github_app.keychain.account` | `alice` |
| `<operator-id>` | 운영 봇의 Agent ID | `operator.agent_id` | `global:claude:operator` |
| `<bot>` | Orca에서 쓰는 운영 봇 이름 | `operator.bot` | 봇을 만들 때 정한 이름 |
| `<항목>` | 운영 봇이 기록을 남기는 Orca 항목. 9단계 전에 봇의 대화에서 `orca bot item add --title "needs-human 기록"`으로 만듭니다. 항목을 두지 않으면 9단계와 10단계, [watches.md](watches.md)의 `<항목>`에 `this chat`을 적습니다 | `operator.log_item`(선택) | `item 7` |
| (없음) | nhctl이 이슈에 쓰는 글과 이슈 양식의 언어 | `language`(선택) | `en`(기본), `ko` |
| (없음) | 운영 봇이 쓰는 글의 언어. 영어 이름으로 적습니다 | `operator.language`(선택) | `language`의 언어(기본), `Japanese` |
| (없음) | 자동화의 시간대. IANA 이름으로 적습니다. 예시 파일에는 주석으로 들어 있습니다 | `timezone`(운영 봇이 있으면 필수) | `Europe/Berlin` |
| `<tool-dir>` | 도구 폴더의 절대 경로 | (없음). nhctl이 자기 실행 위치로 압니다. `config show`와 `config get`에는 `paths.tool_dir`로 나옵니다 | `~/work/needs-human` |
| `<instance-dir>` | 인스턴스 폴더의 절대 경로(2단계에서 정합니다) | (없음). 고른 인스턴스에 따라 정해집니다. `config show`와 `config get`에는 `paths.instance_dir`로 나옵니다 | `~/work/inbox` |
| `<hourly-dir>` | 1시간 점검 결과를 두는 폴더 | `paths.hourly_dir`(선택) | `~/.local/state/needs-human/operator-hourly` |
| `<watch-dir>` | 감시 상태를 두는 폴더 | `paths.watch_dir`(선택) | `~/.local/state/needs-human/watch` |
| `<key>` | 첫 프로젝트의 키 | (없음). `registry/projects.yaml`의 `key`입니다 | `app` |

`language`는 이슈에 쓰는 글의 언어를 정합니다. nhctl의 출력은 언제나 영어이고, 이미 있는 이슈는 설정과 상관없이 nhctl이 아는 모든
언어로 읽습니다. 예시 파일에는 `operator.language: English`도 적혀 있습니다. `ko`를 고르고 운영 봇도 한국어로 쓰게 하려면 그 줄을 지우거나
`Korean`으로 바꿉니다. 나중에 `language`를 바꾸면 이슈 양식을 다시 만들고(5단계), 프롬프트와 전역 지침에 넣은 절도 다시 만들어 넣습니다
(7, 9, 10단계와 [선택 감시](watches.md)).

## 1. 준비물

| 준비물 | 확인 |
| --- | --- |
| macOS(Keychain과 `security` 명령) | `security list-keychains` |
| `repo`와 `project` 권한이 있는 `gh` 로그인 | `gh auth login`(`gh`를 처음 쓸 때. git 인증도 함께 설정합니다)과 `gh auth refresh -s project`를 실행한 뒤 `gh auth status`의 Token scopes에 `repo`와 `project`가 보입니다 |
| 커밋에 쓸 이름과 이메일이 설정된 git | `git config --global user.name`과 `git config --global user.email`이 값을 출력합니다 |
| Python 3.11 이상(nhctl용) | `/opt/homebrew/bin/python3 --version`. Intel Mac에서는 `/usr/local/bin/python3 --version` |
| macOS의 `/usr/bin/python3`(감시 스크립트용, 표준 라이브러리만 씁니다) | `/usr/bin/python3 --version`. Xcode Command Line Tools를 설치하라고 하면 설치합니다 |
| Orca와 운영 봇으로 쓸 봇 하나([Orca 없이 쓰기](#orca-없이-쓰기)를 고르면 필요 없음) | `orca automations trigger-options --bot <bot>` 출력에 `webhook.call`이 있습니다 |

- nhctl에는 `cryptography`와 `PyYAML` 패키지도 필요합니다. `install.sh`(2단계)가 도구 폴더의 전용 환경 `<tool-dir>/.venv`에 내려받습니다. Homebrew의 Python은 바꾸지 않습니다.
- 운영 봇은 Orca 앱에서 만듭니다. 다른 일을 함께 맡은 봇이어도 됩니다.

### Orca 없이 쓰기

- `config/instance.yaml`에서 `operator` 아래의 `bot` 줄을 지웁니다. `agent_id`와 `registry/agents.yaml`의 운영 봇 항목은 그대로 둡니다. 이 Agent ID로만 실행할 수
  있는 명령이 있기 때문입니다. 그런 명령은 프로젝트 워크스페이스 밖에서 `--agent <operator-id>`를 붙여 직접 실행합니다.
- 2단계에서 `registry/projects.yaml`의 `orca.repo`와 `orca.root`, `registry/agents.yaml`의 `terminal_title`은 지웁니다. `orca.workspaces`에는 에이전트가
  일하는 폴더를 적고, 에이전트마다 `workspace`는 남겨 둡니다. nhctl은 명령을 실행한 폴더로 어느 에이전트인지 알아냅니다.
- 봇을 만들지 않고 8, 9, 10단계를 건너뜁니다. App의 webhook은 꺼 둡니다.
- 전역 지침에 넣는 절(7단계)과 스킬에는 운영 봇이 해 준다는 설명이 여러 곳에 있습니다. 절의 제목 바로 아래에 다음 줄을 넣습니다. 운영 봇이 없으니 그 일은 오너가 직접
  하고, 필요하면 세션에서 오너에게 말하라는 뜻입니다.

  ```text
  - There is no operator bot here. The owner does by hand what this section and the skills leave to it, such as `board sync`, `self-update`, setting a work request to Ready and forwarding an answer. When you need the owner to do any of these things, tell them in your session. Do not wait for a message.
  ```

- Decision이나 Approval에 댓글로 답했으면 물어본 에이전트에게 알려 줍니다. 에이전트가 댓글을 읽고 `nhctl decision relay <번호> --comment ...`로
  답을 기록합니다. Discussion, Review, 작업 요청에는 이런 기록을 쓰지 않습니다. 그때도 에이전트에게 알려 주면 이어서 진행합니다.
- 도구 프로젝트의 이슈(needs-human 자체에 관한 것으로, 에이전트가 그리로 옮깁니다)에는 운영 봇만 쓸 수 있습니다. 여기에 댓글로 답했으면 프로젝트 워크스페이스 밖에서 직접 기록합니다.
  댓글의 ID와 `updated_at`은 `nhctl issue show <번호> --json`에 나옵니다. 그다음 물어본 에이전트에게 알려 줍니다.

  ```bash
  nhctl --agent <operator-id> decision relay <번호> --comment <댓글 ID> --at "<updated_at>" --decision "<결정>" --action "<이어서 할 일>"
  ```

- `nhctl self-update`와 `nhctl --agent <operator-id> board sync`를 가끔 실행합니다. 카드를 옮겼거나 양식으로 이슈를 연 뒤에는 꼭 실행합니다.
- 양식으로 Discussion이나 Review를 열었으면 양식에 적은 에이전트의 세션마다 이슈 링크를 직접 알려 줍니다. 대신 알려 주는 봇이 없습니다.
- 양식으로 작업 요청을 열 때는 프로젝트와 받을 에이전트를 직접 고릅니다. 요청을 연 다음 `board sync`를 실행하면 양식의 답이 라벨이 됩니다. 이어서 `nhctl --agent <operator-id> status set <번호> ready`로 요청을 Ready로 바꾸고, 에이전트에게 받으라고 말합니다.
- [프로젝트를 추가할 때](operations.md#프로젝트-추가하기)는 그곳 7번의 내용을 에이전트에게 직접 알려 줍니다. `orca orchestration send`는 Orca가 있어야 쓸 수 있습니다.

## 2. 저장소와 폴더

### 이미 있는 것 확인

먼저 확인합니다. 이 단계의 명령은 자리가 비어 있을 때만 씁니다.

```bash
ls -d <tool-dir> <instance-dir> ~/.config/needs-human/instance ~/.local/bin/nhctl 2>/dev/null
command -v nhctl
```

- 아무것도 출력하지 않으면 계속합니다.
- 경로가 나오면 거기 무엇이 있는지 봅니다. 지금 쓰는 설치라면 이 단계를 따르지 않습니다. 무엇이 빠졌는지는 `nhctl setup status`로 봅니다.
- 계속 쓸 설치가 이미 있고 시험용처럼 그 옆에 하나를 더 만들려면, 아래 두 블록 대신 ["설치를 하나 더 만들 때"](#설치를-하나-더-만들-때)의 블록을 씁니다.

이 단계의 블록은 모두 `&&`로 이어져 있어서, 명령 하나가 실패하면 거기서 멈추고 뒤의 명령은 실행하지 않습니다. 원인을 고치고 실패한 명령부터 이어서 합니다. 나머지만 따로 실행하지 않습니다.

### 도구 폴더

```bash
gh repo clone cozyhous/needs-human <tool-dir> -- --branch release &&
  <tool-dir>/install.sh
```

- `install.sh`가 nhctl을 설치합니다. 하는 일과 멈췄을 때 할 일은 [5단계](#5-nhctl-설치)에 있습니다.

- 고정된 경로에 두고 `release` 브랜치를 유지합니다. nhctl과 스킬 링크가 이 경로를 가리키고, `nhctl self-update`가 이 checkout을
  갱신합니다. worktree는 지워질 수 있으므로 쓰지 않습니다.
- 다른 git 저장소 안에 두지 않습니다. git이 이 폴더를 바깥 저장소의 일부로 보면 `nhctl self-update`와 `skills/install.sh`가 거절합니다.

### 이슈 저장소와 인스턴스 폴더

```bash
gh repo create <repo> --private &&
  gh repo clone <repo> <instance-dir> &&
  git -C <instance-dir> switch -C main &&
  cp -R <tool-dir>/templates/instance/config <tool-dir>/templates/instance/registry \
    <tool-dir>/templates/instance/.gitignore <instance-dir>/ &&
  mkdir -p ~/.config/needs-human &&
  (set -C; echo <instance-dir> > ~/.config/needs-human/instance)
```

- 인스턴스 폴더도 고정된 경로에 두고 `main` 브랜치를 유지합니다.
- `~/.config/needs-human/instance`에는 인스턴스 폴더의 절대 경로 한 줄만 적습니다. nhctl은 `--instance <폴더>`, 환경 변수
  `NHCTL_INSTANCE_DIR`, 이 파일의 순서로 인스턴스 폴더를 정하고, 현재 폴더에서는 찾지 않습니다. 위의 `set -C`는 이미 있는 파일을 덮어쓰지 않게 합니다.
- 복사한 파일의 자리표시자(`<...>`)를 자기 값으로 바꿉니다.
  - `config/instance.yaml`: 아직 모르는 값(보드 번호, App ID, Installation ID)은 3단계와 4단계에서 채웁니다.
  - `registry/projects.yaml`과 `registry/agents.yaml`: 처음에는 도구 프로젝트(nhctl 자체에 관한 이슈를 받습니다), 시범 프로젝트
    하나와 그 조율 세션, 운영 봇만 둡니다. 도구 프로젝트의 키는 예시에서 `needs-human`입니다. 운영 봇이 `coordinator`인 프로젝트가 꼭 하나
    있어야 합니다. 프로젝트 항목은 [operations.md의 "프로젝트 추가하기"](operations.md#프로젝트-추가하기)를 봅니다.
  - 두 Registry 파일에서 시범 프로젝트의 이름은 `example`입니다. 자리표시자가 아니라 보통 값이어서, 그대로 두어도 알려 주는 것이 없습니다. `key`, `name`,
    `label`(`project:<key>`), `board_option`, `project`와 모든 Agent ID(`<key>:claude:main`, `coordinator`와 `writer`에 적힌 것도)에서 `<key>`로 바꿉니다. `terminal_title`,
    `orca.repo`, `orca.root`, `orca.workspaces`에는 Orca에서 쓰는 값을 적습니다. 세션이 하나뿐이면 두 번째 에이전트(`example:claude:api`)와 그 워크스페이스 `api`를
    지웁니다. Codex라면 Agent ID가 나오는 곳마다, 그리고 `engine`에 `claude` 대신 `codex`를 적습니다. 프로젝트의 `repositories`와 `write_back`은 선택입니다. 지우거나, 실제로 있는 저장소만 남깁니다. 운영 봇은 남긴 저장소의 머지된 PR을 읽습니다(["프로젝트 추가하기"](operations.md#프로젝트-추가하기)의 8번). 2단계와 3단계에서 같은 이름으로 라벨과 보드 옵션을 만듭니다.
- 이슈 양식에는 보드 번호가 필요하므로 5단계에서 만듭니다.
- 다른 저장소에서 이슈를 옮겨 와 글에 옛 번호가 남아 있으면 `link_bare_numbers`를 `false`로 둡니다. 그러면 nhctl이 이름 없이 적은
  `#<번호>`를 관계나 언급으로 세지 않습니다. GitHub 화면에서는 그대로 링크로 보입니다.
- `gh issue transfer`는 이슈가 실제로 옮겨지기 전에 답합니다. 30초쯤 걸릴 수 있습니다. 그동안 옛 이슈는 열려 있고, 새 저장소에는 라벨이 없는 사본이 보일 수 있습니다. 옮긴 이슈는 번호가 새로 붙고, 이슈와 댓글의 ID도
  바뀝니다.
- `config/`, `registry/`, `.gitignore`를 커밋하고 `git -C <instance-dir> push -u origin main`으로 push합니다. 그 뒤 `nhctl setup status`에서 `repository` 단계가 `blocked`로 나올 수 있습니다. setup이 만든 저장소가 아니기 때문입니다. 4단계에서 `adopt`로 연결하므로 저장소를 또 만들지 않습니다. 그 뒤로 두 번 더 커밋합니다. 4단계에서 키를 Keychain에 넣기 전에 보드 번호 등 그때까지 채운 값을, 5단계에서 App의 값과 양식을 커밋합니다.

확인:

- `gh repo view <repo> --json visibility -q .visibility`가 `PRIVATE`를 출력합니다.
- `nhctl setup status`가 맨 앞에 두 폴더의 위치를 출력합니다. `settings` 단계는 `done`이고, 뒤의 단계에서 채울 값이 함께 나옵니다.

### 설치를 하나 더 만들 때

이 macOS 사용자에게 이미 설치가 있고 그것을 계속 쓸 때만 해당합니다. `~/.local/bin/nhctl` 링크와 `~/.config/needs-human/instance` 파일은 먼저 있던 설치의 것이므로, 이 블록은 `install.sh`를 실행하지 않고 그 파일도 쓰지 않습니다.
`<tool-dir>`, `<repo>`, `<instance-dir>`에는 아직 없는 것을 정합니다.

```bash
gh repo clone cozyhous/needs-human <tool-dir> -- --branch release &&
  gh repo create <repo> --private &&
  gh repo clone <repo> <instance-dir> &&
  git -C <instance-dir> switch -C main &&
  cp -R <tool-dir>/templates/instance/config <tool-dir>/templates/instance/registry \
    <tool-dir>/templates/instance/.gitignore <instance-dir>/
```

- 이 문서의 `nhctl`은 모두 `<tool-dir>/bin/nhctl --instance <instance-dir>`로 바꿔 씁니다. `NHCTL_PYTHON`에는 먼저 있던 설치의 Python(그 도구 폴더의 `.venv/bin/python3`)을 넣습니다.
- 설정의 `paths.state_dir`과 `github_app.keychain.service`에는 다른 데서 쓰지 않는 값을 넣고, `paths.hourly_dir`과 `paths.watch_dir`은 뺍니다.
- 복사한 파일을 위와 같이 채우고 라벨부터 이어서 합니다. 5단계에서는 `install.sh`를 빼고 거기 있는 "확인"부터 합니다. 6~10단계는 하지 않습니다. 에이전트와 운영 봇은 `--instance` 없이 `nhctl`을 부르므로 이 단계들은 먼저 있던 설치에서만 합니다. 운영 봇까지 있는 설치를
  하나 더 만들려면 다른 macOS 사용자를 씁니다.

### 라벨

이슈의 유형, 프로젝트, 상태, 우선순위, Blocking은 라벨로 나타냅니다. 색과 뜻은
[design.md의 "Labels"](../../design.md#labels)와 같습니다. `--force`를 주면 이미 있는 라벨은 색과 설명만 고칩니다.

```bash
R=<repo>
gh label create "type:decision"      -R "$R" --force --color 8250df --description "오너가 고르는 기술·제품·정책 선택"
gh label create "type:discussion"    -R "$R" --force --color 218bff --description "에이전트 간 의견 조율과 합의"
gh label create "type:review"        -R "$R" --force --color 2da44e --description "설계·구현 결과 검토 의견"
gh label create "type:approval"      -R "$R" --force --color bf3989 --description "배포·마이그레이션 등 특정 실행의 승인·거절"
gh label create "type:request"       -R "$R" --force --color bc4c00 --description "오너가 맡기는 작업 요청"
gh label create "status:open"        -R "$R" --force --color 8c959f --description "등록됨. 배경·선택지 정리 전"
gh label create "status:discussing"  -R "$R" --force --color 218bff --description "배경·선택지·추천안을 정리하는 중"
gh label create "status:draft"       -R "$R" --force --color d0d7de --description "다듬기 전 작업 요청 초안"
gh label create "status:ready"       -R "$R" --force --color 1f883d --description "보낼 수 있는 작업 요청"
gh label create "status:in-progress" -R "$R" --force --color 0969da --description "에이전트가 받아 진행 중인 작업 요청"
gh label create "status:needs-human" -R "$R" --force --color e16f24 --description "오너 판단 대기"
gh label create "status:decided"     -R "$R" --force --color 2da44e --description "오너가 결정·승인·거절함(닫힘)"
gh label create "status:resolved"    -R "$R" --force --color 8250df --description "합의·검토·작업 완료 또는 취소·중복(닫힘)"
gh label create "priority:P0"        -R "$R" --force --color cf222e --description "즉시 판단 필요"
gh label create "priority:P1"        -R "$R" --force --color e16f24 --description "이번 주기 안에 판단"
gh label create "priority:P2"        -R "$R" --force --color d4a72c --description "다음 주기까지 판단"
gh label create "priority:P3"        -R "$R" --force --color 8c959f --description "여유 있을 때 판단"
gh label create "blocking"           -R "$R" --force --color b60205 --description "판단이 늦으면 작업이 막힘"
gh label create "project:needs-human" -R "$R" --force --color 0b7285 --description "도구 자체(nhctl·운영 규칙·시험)"
gh label create "project:<key>"      -R "$R" --force --color 0e8a7d --description "<프로젝트 이름> 프로젝트"
```

- GitHub이 새 저장소에 넣는 기본 라벨 열 개(`accessibility`, `bug`, `enhancement` 등)는 쓰지 않습니다. 헷갈리면 `gh label delete <이름> -R "$R" --yes`로 지웁니다.

확인: `gh label list -R "$R" --limit 100`에 위 라벨 20개가 보입니다.

## 3. Projects 보드

보드는 보통 오너의 개인 계정에 만듭니다. 조직의 보드를 쓰려면 `board.owner`에 그 조직을 적고 아래의 `--owner`에도 조직 이름을 씁니다. 보드 필드는 라벨을 복제한 것이고, 우선순위와 오너의 판단을 기다리는 이슈를 보여 줍니다. GitHub App은
개인 계정의 보드에 접근하지 못하므로, 보드를 만드는 일과 이후의 보드 쓰기는 모두 오너의 `gh` 로그인(`project` 권한)으로 합니다.
이슈를 만들거나 라벨, 상태를 바꾸는 nhctl 명령은 끝날 때 그 이슈의 보드 항목을 맞춥니다(즉시 반영). 오너가 옮긴 카드와 그동안 놓친 것은 운영 봇이 매시간
실행하는 `nhctl board sync`가 처리합니다.

### 보드와 필드

```bash
gh project create --owner <owner> --title "Needs Human" --format json --jq .number
gh project link <board> --owner <owner> --repo <repo>
gh project field-create <board> --owner <owner> --name Kind     --data-type SINGLE_SELECT --single-select-options "Decision,Discussion,Review,Approval,Request"
gh project field-create <board> --owner <owner> --name Project  --data-type SINGLE_SELECT --single-select-options "<key>,needs-human"
gh project field-create <board> --owner <owner> --name Priority --data-type SINGLE_SELECT --single-select-options "P0,P1,P2,P3"
gh project field-create <board> --owner <owner> --name Blocking --data-type SINGLE_SELECT --single-select-options "Yes"
```

- 첫 명령이 보드 번호를 출력합니다. 다음 명령들의 `<board>`에 이 번호를 넣습니다. 제목은 다르게 정해도 됩니다. nhctl은 제목을 쓰지 않습니다.
- 유형을 넣는 필드 이름은 `Kind`입니다. `Type`은 GitHub의 이슈 유형에 예약된 이름이라 쓸 수 없습니다.
- Blocking의 옵션은 `Yes` 하나입니다. 비어 있으면 막는 작업이 없다는 뜻입니다.
- 기본 Status 필드의 옵션은 보드 웹 페이지의 필드 설정에서 바꿉니다. Todo와 Done을 지우고 Open, Draft, Discussing, Ready, In Progress,
  Needs Human, Decided, Resolved를 이 순서로 둡니다(기본으로 있는 In Progress는 그대로 씁니다). Draft, Ready, In Progress는 작업
  요청에만 씁니다. nhctl은 이 이름으로 옵션을 찾습니다.
- 이미 쓰고 있는 보드에 옵션을 더할 때는 기존 옵션의 ID를 유지해야 합니다. ID가 바뀌면 그 옵션을 쓰던 항목의 값이 지워집니다. 웹 페이지에서
  더하거나, GraphQL `updateProjectV2Field`에 기존 옵션은 모두 `id`와 함께 넘기고 새 옵션만 `id` 없이 넘깁니다.
- Done을 지우면 Done으로 바꾸던 기본 자동화(Item closed, Pull request merged 등)는 대상이 없어져 꺼집니다. Workflows 페이지에 경고가 보여도
  다시 켜거나 다른 상태를 고르지 않습니다. 이유는 아래 "기본 자동화"에 있습니다.
- `gh`로 만든 옵션은 모두 회색입니다. 색은 필드마다 설정에서 고를 수 있습니다. nhctl은 색을 쓰지 않습니다.
- `instance.yaml`의 `board`를 채웁니다.

확인: `gh project field-list <board> --owner <owner>`에 Status, Kind, Project, Priority, Blocking이 보이고, 보드 설정에서 Status 필드의
옵션이 여덟 개입니다.

### 뷰

뷰는 보드 웹 페이지에서 만들고 필터, 정렬, 그룹도 거기서 정합니다. **View**에서 고릅니다. 예를 들어 정렬은 View → Sort by → Priority입니다. 필드를 한 번 누르면 오름차순, 두 번 누르면 내림차순입니다. 그다음
**Save view**를 누르고, 확인 창 "Save display options for …?"에서 **Save**를 누릅니다. 마지막 Save를 누르지 않으면 저장되지 않습니다.

| 뷰 | 필터 | Group by | Sort by | 용도 |
| --- | --- | --- | --- | --- |
| Needs me | `status:"Needs Human"` | 없음 | Priority 오름차순 | 오너가 지금 판단할 것. 기본 뷰 |
| All | 없음 | Project | Updated 내림차순 | 전체를 상태별 열로 나눠 봄 |
| Blocked | `is:open blocking:Yes` | 없음 | Priority 오름차순 | 작업을 막고 있는 것 |
| Discussing | `is:open status:Discussing` | 없음 | Priority 오름차순 | 아직 정리 중인 것 |
| By Project | `is:open` | Project | Priority 오름차순 | 프로젝트별로 열린 이슈 |
| Decisions | `kind:Decision,Approval` | Status | Updated 내림차순 | 결정과 승인(닫힌 것 포함) |
| Work Requests | `kind:Request is:open` | Status | Priority 오름차순 | 오너가 맡긴 일과 진행 상태 |

- 뷰 이름은 바꿔도 됩니다. nhctl은 뷰를 쓰지 않습니다.
- All은 레이아웃을 Board로 하고 열을 나누는 필드(Column by)를 Status로 정합니다. 나머지 뷰는 표(Table)입니다.
- 표에는 제목 다음에 Priority, Blocking, Kind, Project, Status 필드를 이 순서로 보이게 하고 나머지는 숨깁니다. 열은 머리를 끌어서 옮깁니다.
- Updated로 정렬하면 Decisions 표에 이 필드가 더해집니다. 그대로 둬도 됩니다.
- `nhctl setup`도 뷰를 만들지만, GitHub가 명령으로는 Updated 정렬을 받지 않습니다. All과 Decisions의 정렬은 위의 방법으로 화면에서 정합니다.
- 탭은 위 표의 순서대로 끌어 놓습니다. 보드를 열면 맨 왼쪽 탭이 먼저 보이므로 Needs me가 첫 번째여야 합니다.
- Needs me는 보드의 상태로 거릅니다. 웹 화면에서 닫은 이슈는 다음 보드 동기화 전까지 남아 있을 수 있습니다.

확인: 오너의 답을 기다리는 질문이 있으면 보드가 이렇게 보입니다.

[![Needs Human이라는 GitHub Projects 보드에서 Needs me 뷰를 연 화면. 사람의 답을 기다리는 결정 세 건과 승인 한 건이 우선순위, 유형, 프로젝트, 상태와 함께 표로 보인다.](../../images/board-example.png)](../../images/board-example.png)

*Needs me 뷰의 예입니다. 사람의 답을 기다리는 결정과 승인이 보입니다. 프로젝트와 이슈는 지어낸 것입니다. 누르면 원래 크기로 볼 수 있습니다.*

### 기본 자동화

보드 오른쪽 위의 `⋯` → Workflows에서 설정합니다.

- **Auto-add to project를 켭니다.** Edit을 누르고 저장소 `<repo>`와 필터 `is:issue`를 정한 뒤 Save and turn on workflow를 누릅니다. 새 이슈를
  보드에 올리기만 하고 필드는 바꾸지 않습니다. GitHub Free에서는 이 자동화를 하나만 만들 수 있습니다. 없어도 됩니다. 빠진 이슈는 nhctl이
  직접 올립니다.
- **Auto-archive items를 켭니다.** 14일 동안 바뀌지 않은 닫힌 항목(Decided, Resolved)을 보관해 보드를 작게 유지합니다. Edit을 누르고 필터를
  `is:issue is:closed updated:<@today-14d`로 정합니다. 아직 저장하지 않습니다.
  - `updated:<@today-14d`는 마지막으로 바뀐 때가 14일보다 더 전이라는 뜻, 곧 14일 동안 바뀌지 않았다는 뜻입니다. GitHub 문서의 값
    설명("the last 14 days")은 반대로도 읽히므로 방향부터 확인합니다.
  - 필터를 넣으면 Workflows 페이지에 조건에 맞는 기존 항목 수가 나옵니다. 자동화를 켜면 그 항목이 바로 보관됩니다. 이 수를 아래 명령의
    결과(14일 넘게 바뀌지 않은 닫힌 이슈 수, 읽기만 합니다)와 비교합니다. 날짜는 오늘에서 14일을 뺀 날입니다. 보드 필드를 바꾼 것도 항목이
    바뀐 것으로 치므로, 페이지의 수가 같거나 조금 적으면 맞습니다. 최근 14일 안에 바뀐 닫힌 이슈 수(`updated:>=<날짜>`)와 같으면 방향이
    반대이니 저장하지 않습니다.
  - 두 이슈 수가 서로 같으면 이 방법으로는 방향을 알 수 없습니다. 새 보드에서는 둘 다 0입니다. 이때는 필터가 위의 식과 글자까지 같은지만 확인하고, 닫힌 지
    14일이 넘은 이슈가 생기면 이 페이지에서 수를 다시 비교합니다.

    ```bash
    gh issue list -R <repo> --state closed --search "updated:<YYYY-MM-DD" --limit 1000 --json number --jq length
    ```

  - 방향이 맞으면 Save and turn on workflow를 누릅니다.
  - 보관된 항목은 뷰에서 사라지고 필드 값은 남습니다. `board sync`와 즉시 반영은 닫힌 이슈의 보관된 항목을 건드리지 않습니다. 이슈가 다시
    열리면 보관을 풀고 맞춥니다(design.md의 "Syncing labels and the board").
- **나머지는 이름과 관계없이 모두 끕니다.** GitHub는 새 보드에 자동화 몇 개를 켜 두는데, 어떤 것인지는 바뀔 수 있으므로 목록을 끝까지 봅니다. 2026년 12월에 만든 보드에서는 Pull request linked to issue와 Auto-add
  sub-issues to project가 켜져 있었고, Item closed, Pull request merged, Auto-close issue, Item added to project는 꺼져 있었습니다.
- 이슈를 올리기만 하는 자동화를 하나 더 쓰려면 이름을 `Auto-add to project`로 시작하게 짓습니다. `nhctl setup`은 이름으로 구분합니다.
- 이유: 기본 자동화가 바꾼 값은 오너가 옮긴 카드와 구분되지 않아서 `board sync`가 그 값을 라벨에 옮깁니다. 또 Item closed는 닫힌 이슈를 모두
  한 상태로 보내는데, 닫힌 이슈는 Decided이거나 Resolved입니다.

확인: 5단계를 마친 뒤 `nhctl issue create`로 이슈를 하나 만듭니다. 명령이 끝나면 이슈가 보드에 있고 필드가 라벨과 같습니다. 오너가 GitHub에서
연 이슈는 Auto-add가 올리고, 운영 봇의 다음 `board sync`(webhook 실행이나 1시간 점검)가 필드를 채웁니다.

## 4. GitHub App

에이전트는 이 App으로만 이슈 저장소에 씁니다. 댓글의 작성자는 `<app-slug>[bot]`으로 보이고, 글의 첫머리에 그 글을 쓴 에이전트(Agent ID)가
적힙니다.

### 만들기

GitHub Settings → Developer settings → GitHub Apps → New GitHub App을 열고 다음을 채웁니다.

- GitHub App name: GitHub 전체에서 겹치지 않아야 합니다. `alice-needs-human`처럼 영어 소문자와 하이픈만 쓰면 `<app-slug>`와 같아집니다.
- Homepage URL: `https://github.com/<repo>`
- Webhook: 지금은 Active를 끕니다. URL은 9단계에서 넣습니다.
- Repository permissions: **Issues만 Read and write**. Metadata Read-only는 자동으로 붙습니다. 나머지는 모두 No access로 둡니다. 보드 권한은 주지
  않습니다. 주어도 App은 개인 계정의 보드에 쓸 수 없습니다.
- Where can this GitHub App be installed: Only on this account

App 페이지에 있는 값 두 개가 `instance.yaml`에 들어갑니다. 둘 다 비밀이 아닙니다. 아래의 `import-key`가 둘 다 적습니다.

- `github_app.app_id`: General 페이지 위쪽 About에 있는 **App ID**입니다.
- `github_app.slug`: 그 페이지의 주소 `https://github.com/settings/apps/<app-slug>`의 마지막 부분입니다. GitHub는 주소에서 App 이름을 소문자로 바꾸고 공백을 하이픈으로 바꿉니다. nhctl은 이 값으로 자기가 쓴
  댓글을 알아봅니다.

### 개인 키를 Keychain에 넣기

이 단계는 에이전트를 거치지 않고 자기 터미널에서 직접 합니다. General 페이지의 Private keys에서 Generate a private key를 누르면 `.pem` 파일을 받습니다.

nhctl은 이름만 같은 다른 저장소에서 일하지 않도록, 지금 저장소가 맞는지 먼저 확인받습니다. 첫 `plan`이 저장소의 ID를 보여 줍니다. `adopt` 뒤의 `plan`은 그 ID가 설정에 어떻게 들어가는지 보여 주고, `apply`가 커밋해
push합니다. setup은 파일에 다른 변경이 없을 때만 이렇게 하므로, 지금까지 채운 값을 먼저 커밋합니다. 그 전에 무엇이 있는지 봅니다.

```bash
git -C <instance-dir> status --short --branch
git -C <instance-dir> remote get-url --push --all origin
git -C <instance-dir> fetch origin && git -C <instance-dir> log --oneline --left-right origin/main...HEAD
git -C <instance-dir> diff HEAD -- config/instance.yaml registry/projects.yaml registry/agents.yaml
```

- 첫 줄은 `## main`이거나 그 뒤에 `...origin/main`이 붙은 것이어야 합니다. 이름이 더 길면 다른 브랜치입니다. 주소는 `<repo>`의 것 하나만 나와야 합니다.
- `log`는 아무것도 출력하지 않아야 합니다. `>`로 시작하는 줄은 GitHub에 없는 커밋이고, `<`로 시작하는 줄은 여기에 없는 커밋입니다. 누구의 커밋인지 먼저 확인합니다.
- diff에는 직접 채운 것만 있어야 합니다. 아무것도 없으면 다음 두 블록은 건너뜁니다.
- `status`에 다른 파일이 나오면 그대로 둡니다. 다음 블록은 이 세 파일만 커밋합니다.
- 이 세 파일 가운데 하나라도 `status`의 첫 칸에 글자가 있으면(`M `이나 `MM`) 스테이징해 둔 내용이 있는 것입니다. 위의 diff는 마지막 커밋과 지금 파일을 비교합니다. 그래서 스테이징한 뒤 파일에서 없어진 내용은 나오지 않고, 커밋하면 사라집니다. `git -C <instance-dir> diff --cached`로
  봅니다. 직접 한 것이면 `git -C <instance-dir> restore --staged <파일>`로 스테이징을 취소합니다. 파일의 내용은 그대로 남습니다. 직접 한 것이 아니면 먼저 물어봅니다.

```bash
test "$(git -C <instance-dir> branch --show-current)" = main &&
  git -C <instance-dir> diff --cached --quiet -- config/instance.yaml registry/projects.yaml registry/agents.yaml &&
  git -C <instance-dir> commit --only -m "Fill in the settings" -- config/instance.yaml registry/projects.yaml registry/agents.yaml &&
  git -C <instance-dir> show --stat HEAD
```

이 블록은 `main`이고 이 파일들에 스테이징해 둔 내용이 없을 때만 커밋합니다. 아무것도 나오지 않으면 둘 중 하나가 맞지 않아 커밋하지 않은 것입니다. 커밋했으면 새 커밋이 나옵니다. 이 파일들만 들어 있으면 push합니다. push가 실패하면 원인을 고치고 이 줄만 다시 실행합니다.

```bash
git -C <instance-dir> push origin <새 커밋의 SHA>:refs/heads/main
```

이어서 실행합니다.

```bash
nhctl setup plan repository
nhctl setup adopt repository --id <저장소 ID> --yes
nhctl setup plan repository
nhctl setup apply repository --yes --plan <plan의 ID>
nhctl setup import-key <받은 파일>.pem --app-id <App ID>
```

- `import-key`는 어느 App의 키인지 GitHub에 묻고, 키를 base64로 바꿔 Keychain에 넣고, 다시 읽어 비교합니다. 키가 프로그램의 인자에 들어가지 않으므로 프로세스 목록에 나타나지
  않습니다.
- 항목 이름과 계정은 `instance.yaml`의 `github_app.keychain`에 있습니다. 같은 이름의 항목에 다른 키가 들어 있으면 그대로 두고 멈춥니다. 그때는 다른 이름을 정합니다.
- 키를 Keychain에 넣었다고 나오면 명령이 알려 준 대로 `rm`으로 이 파일 하나만 지웁니다. 휴지통을 거치지 않고 바로 지워집니다. 중간에 멈췄으면 파일을 남겨 둡니다. 메시지를 보고 다시 합니다.
- 이제 `instance.yaml`에 App ID와 slug가 적혀 있습니다. 5단계에서 커밋합니다. 명령이 다음에 하라고 알려 주는 `nhctl setup plan app`은 명령으로 설치할 때의 순서이고, 두 값을 바로 커밋합니다. 손으로 할 때는 건너뜁니다.
- 키를 채팅, 이슈, 파일로 보내지 않습니다. 에이전트는 Keychain 항목의 이름만 씁니다.
- 같은 macOS 사용자의 다른 프로그램도 `security`로 이 항목을 읽을 수 있습니다.

확인: `security find-generic-password -a <keychain-account> -s <keychain-item> >/dev/null && echo ok`가 `ok`를 출력합니다. `-w`를 붙이지 않으면 키는 출력되지
않습니다.

### 설치

App은 이 이슈 저장소에만 씁니다. 다른 일에 쓰고 있는 App이 있으면 그대로 두고 하나 더 만듭니다.

App 페이지에서 Install App → 오너 계정 → **Only select repositories** → `<repo>`를 고릅니다. 설치하면 브라우저 주소가
`.../installations/<숫자>`로 끝납니다. 이 숫자가 **Installation ID**입니다. `instance.yaml`의 `github_app.installation_id`에 적습니다.

나중에 App이 쓸 저장소를 바꾸면 Repository access에서 **Save**까지 눌러야 합니다. 누르지 않으면 전에 고른 것이 그대로 남고 nhctl이 404로 실패합니다.

확인:

- 설치 페이지에 "Read and write access to issues"와 "Read access to metadata"가 보이고, 저장소는 `<repo>` 하나입니다.
- `nhctl --agent <operator-id> issue list --limit 1`이 성공하면 키와 설치 토큰이 제대로 된 것입니다. 404로 실패하면 Repository access에 `<repo>`가 저장돼 있는지부터 봅니다. 이 토큰은
  `<repo>`만 볼 수 있습니다. 다른 저장소를 조회하면 GitHub가 404로 답합니다(design.md의 "Technical checks").

## 5. nhctl 설치

2단계에서 `install.sh`를 실행했습니다. 언제든 다시 실행해도 됩니다. 이미 맞는 것은 그대로 둡니다. [설치를 하나 더 만들 때](#설치를-하나-더-만들-때)는 실행하지 않습니다. 링크가 첫 설치의 것이기 때문입니다. 아래의
"확인"부터 합니다.

```bash
<tool-dir>/install.sh
```

- 두 패키지가 들어 있는 환경 `<tool-dir>/.venv`와, `<tool-dir>/bin/nhctl`을 가리키는 링크 `~/.local/bin/nhctl`을 만듭니다. `--dry-run`은 할 일을 알려 주기만 하고, `--python <경로>`는 환경을 만들 Python을 정합니다. `sudo`는 필요 없고
  셸 프로필을 고치지 않습니다. `~/.local/bin`이 `PATH`에 없으면 프로필에 넣을 줄을 알려 줍니다.
- **`nhctl`이 이미 있다고 나오면** 아무것도 바꾸지 않은 것이고, 어디에 무엇이 있는지 보여 줍니다.
  - 더 쓰지 않는 도구 폴더로 가는 내 링크면 그 링크를 지우고 `install.sh`를 다시 실행합니다.
  - 다른 프로그램이면 여기서 멈춥니다. 예를 들어 Nocalhost의 명령도 이름이 `nhctl`입니다. 에이전트와 스크립트가 그 프로그램을 부르게 되므로, 그 프로그램이 `PATH`에 없는 환경에만 needs-human을 설치합니다.
- 이 이름의 셸 함수나 alias는 스크립트가 볼 수 없습니다. 자기 셸에서 `command -v nhctl`을 실행합니다. `~/.local/bin/nhctl`의 전체 경로가 나와야 합니다.
- nhctl은 `NHCTL_PYTHON`, `install.sh`가 만든 환경, `/opt/homebrew/bin/python3`, `PATH`의 `python3` 순서로 Python을 고릅니다. 고른 Python이 실행되지 않거나, 3.11보다 낮거나, 두 패키지
  가운데 하나라도 없으면 쓸 수 있는 `python3.N`을 찾습니다. `/opt/homebrew/bin`을 먼저 보고, 다음으로 `/usr/local/bin`과 `PATH`에서 처음 찾은 `python3`의 폴더를 보며, 폴더마다 높은
  버전부터 봅니다. 찾은 Python으로 실행하고 stderr에 한 줄로 알립니다. 이때 pyenv, asdf, mise의 shim은 건너뜁니다. `NHCTL_PYTHON`을 정했으면 다른 Python을 찾지 않습니다. 쓸 수 있는 Python이
  없으면 확인한 Python마다 이유를 알리고 1로 끝납니다. 패키지를 자동으로 설치하지는 않으므로 `install.sh`를 다시 실행합니다.
- 보드에 바로 반영하려면 에이전트가 nhctl을 실행하는 환경에서 오너의 `gh` 로그인(`project` 권한)을 쓸 수 있어야 합니다. `gh auth status`로 권한을
  확인합니다. 쓸 수 없어도 명령은 성공하고 stderr에 한 줄을 씁니다. 보드는 1시간 점검이 맞춥니다.
- sandbox 안에서 실행되는 에이전트는 Keychain이나 GitHub에 접근하지 못할 수 있습니다. nhctl은 sandbox 밖에서 실행하게 합니다.

확인(프로젝트 워크스페이스 밖에서 실행합니다. 그 안에서는 nhctl이 다른 에이전트의 ID를 거절합니다):

```bash
nhctl --version
nhctl --agent <operator-id> whoami
nhctl --agent <operator-id> issue list --limit 1
```

첫 명령은 버전과 두 폴더를 보여 줍니다. 두 번째 명령은 Registry와 권한을, 세 번째 명령은 App 키와 설치 토큰을 확인합니다.

### 이슈 양식 만들기

양식의 원본은 `templates/instance/issue-forms/`에 언어별 폴더로 있습니다. Decision, Discussion, Review, Approval, 작업 요청(`request.yml`)
양식과, 쓰기 권한이 없는 사람이 빈 이슈를 만들지 못하게 하는 `config.yml`입니다. 설정과 Registry의 값으로 채워 인스턴스 폴더에 넣습니다.

```bash
mkdir -p <instance-dir>/.github/ISSUE_TEMPLATE
for form in <tool-dir>/templates/instance/issue-forms/$(nhctl config get language)/*.yml; do
  nhctl config render "$form" > <instance-dir>/.github/ISSUE_TEMPLATE/"$(basename "$form")"
done
```

운영 봇이 없으면 위 `for` 문에서 `*.yml`을 `without-bot/*.yml`로 바꿔 한 번 더 실행합니다. 그러면 양식 다섯 개가 직접 할 일을 안내하는 것으로 바뀌고, `config.yml`은 그대로 남습니다. 그다음 확인합니다.

```bash
nhctl config check
nhctl projects
```

- 담당자(`assignees`), 보드(`projects`), 프로젝트 선택지가 채워집니다. 오너, 보드, 프로젝트, 언어가 바뀌거나 운영 봇을 더하거나 빼면 양식을 다시 만듭니다. `nhctl setup plan forms`로도 할 수 있습니다.
- `config check`는 설정, Registry, 양식이 서로 맞는지 봅니다. 모르는 설정 키, 빈 이슈를 막지 않는 `config.yml`, 오너가 담당자가 아닌
  Decision·Approval 양식, 다른 저장소가 쓰는 상태 폴더도 알립니다.

이제 `config/instance.yaml`을 양식과 함께 커밋합니다. 추적하는 파일에 커밋하지 않은 변경이 남아 있으면 `nhctl self-update`가 인스턴스 폴더의
갱신을 거절하고, 그 때문에 운영 봇이 매시간 깨어납니다. 4단계처럼 무엇이 바뀌었는지 먼저 봅니다(`status`, `log`, `diff`). 이 블록의 조건은 4단계의 블록과 같습니다. 설정 파일과 방금 만든
여섯 파일만 커밋하고, 양식 폴더에 있는 다른 파일은 그대로 둡니다.

```bash
(
  cd <instance-dir> &&
    set -- .github/ISSUE_TEMPLATE/{approval,config,decision,discussion,request,review}.yml &&
    test "$(git branch --show-current)" = main &&
    git diff --cached --quiet -- config/instance.yaml "$@" &&
    git add -N -- "$@" &&
    git commit --only -m "Make the issue forms" -- config/instance.yaml "$@" &&
    git show --stat HEAD
)
```

새 커밋에 이 파일들만 들어 있으면 4단계처럼 push합니다: `git -C <instance-dir> push origin <새 커밋의 SHA>:refs/heads/main`

확인: `config check`가 0으로 끝나고, `nhctl projects`에 `<key>`와 `needs-human`이 나오고(`example`은 없어야 합니다), `git -C <instance-dir> status --short`가 아무것도 출력하지 않습니다.
GitHub는 기본 브랜치의 양식만 보여 줍니다. push한 뒤 New issue 페이지에 양식 다섯 개가 보입니다. 양식이 운영 봇의 유무에 맞는지는 push한 뒤 `nhctl setup status forms`로 확인합니다. `config check`는 이것을 보지 않습니다. 쓰기 권한이 있는 사람, 곧 오너에게는 관리자용이라고 표시된 빈 이슈 항목이 남아 있을 수
있습니다. 빈 이슈에는 라벨이 붙지 않으므로 쓰지 않습니다.

### 갱신과 보드

- **갱신.** `nhctl self-update`가 도구 폴더와 인스턴스 폴더를 갱신합니다. 운영 봇이 있으면 매시간 실행하며, 기본값으로는 두 폴더를 모두 갱신합니다. 도구를 승인할 때만 갱신하는 방법과 봇이 없을 때 할 일: [operations.md의 "갱신"](operations.md#갱신).
- **보드 즉시 반영.** 이슈를 만들거나 라벨, 상태를 바꾼 명령은 끝날 때 보드도 맞춥니다: [commands.md](commands.md#보드-즉시-반영).

## 6. 스킬 설치

`skills/install.sh`는 세 스킬(에이전트용, 운영 봇용, 설치용)을 `~/.agents/skills/`와 `~/.claude/skills/`에 심볼릭 링크로 설치합니다.

```bash
<tool-dir>/skills/install.sh --dry-run
<tool-dir>/skills/install.sh
```

- `--dry-run`은 링크를 만드는 명령을 출력하기만 합니다.

- `~/.agents/skills/<스킬>`은 `<tool-dir>/skills/<스킬>`을, `~/.claude/skills/<스킬>`은 `~/.agents/skills/<스킬>`을 가리킵니다. Codex는 앞의 폴더를,
  Claude Code는 뒤의 폴더를 읽습니다.
- worktree에서 실행해도 링크는 스크립트가 들어 있는 저장소의 기본 checkout을 가리킵니다. 다른 checkout을 쓰려면 `--source <경로>`를 줍니다. `--source` 없이
  실행했는데 git이 도구 폴더를 다른 저장소의 일부로 보면(clone하지 않고 그 저장소 안에 복사한 경우) 아무것도 설치하지 않고 1로 끝납니다.
- 같은 이름이 이미 있으면 무엇이든 그대로 둡니다. 다른 checkout을 가리키거나 끊어진 링크도 그대로 둡니다. 다른 설치가 쓰고 있을 수 있기 때문입니다. 이때 스크립트는 무엇이 있는지 알리고 1로 끝납니다. 아무도 쓰지 않는
  것이면 직접 지우고 다시 실행합니다. 스크립트는 몇 번을 다시 실행해도 됩니다.
- 링크가 도구 폴더를 가리키므로 `nhctl self-update`로 스킬도 함께 갱신됩니다. `--source`로 고른 checkout은 갱신하지 않습니다.
- `--uninstall`은 이 스크립트가 지금 만들 링크와 대상이 같은 링크만 지웁니다. `--source`를 주고 설치했으면 지울 때도 같은 `--source`를 줍니다.

확인: `ls -l ~/.agents/skills/needs-human-* ~/.claude/skills/needs-human-*`에서 링크가 위의 대상을 가리킵니다.

## 7. 에이전트 규칙

모든 에이전트가 읽는 전역 지침(예: `~/.agents/AGENTS.md`)에 needs-human 절을 넣습니다. Claude Code는 `~/.claude/CLAUDE.md`를, Codex는
`~/.codex/AGENTS.md`를 읽습니다. 두 파일이 공유 파일 하나를 가리키게 할 수 있습니다. 원본은
`skills/needs-human-operator/templates/agents-md-section.md`입니다. `{{...}}` 자리를 채워(아래 "템플릿 채우기") 결과를 붙여 넣습니다.

- Claude Code와 Codex는 다음이 다릅니다.

  | | Claude Code | Codex |
  | --- | --- | --- |
  | 전역 지침 | `~/.claude/CLAUDE.md`. `@~/.agents/AGENTS.md` 한 줄로 공유 파일을 불러올 수 있습니다 | `~/.codex/AGENTS.md`. 공유 파일을 가리키는 심볼릭 링크로 둘 수 있습니다 |
  | 스킬 | `~/.claude/skills/` | `~/.agents/skills/` |
  | 권한 | 권한 모드에 따라 `nhctl`과 `orca`를 실행하기 전에 묻습니다. 설정에서 두 명령을 허용할 수 있습니다 | sandbox가 Keychain과 GitHub를 막을 수 있습니다. `nhctl`과 `orca`는 sandbox 밖에서 실행하게 합니다 |

- `{{SCOPE}}`에는 이 절을 적용할 프로젝트를 적습니다. 처음에는 프로젝트 하나로 시작합니다. 예:
  ``app 프로젝트(`~/work/app`와 `~/orca/workspaces/app/*`의 모든 checkout과 worktree)``
- 시범 프로젝트에서 문제가 없으면 다른 프로젝트를 더합니다.
- 이 절은 오너가 승인한 PR을 그 PR을 만든 에이전트가 머지하게 합니다. 머지를 직접 하려면 자기 규칙을 한 줄 더하고([install.md의 5단계](install.md#5-감시-스킬-지침)), 조율 세션에 보내는 메시지(["프로젝트 추가하기"](operations.md#프로젝트-추가하기)의 7번)에도 똑같이 적습니다.
- 이 단계는 `nhctl setup plan rules`로도 할 수 있습니다. `paths.rules_files`에 적은 파일에 절을 두 표시 사이에 넣고, 나중에 달라지면 고칩니다. 표시 없이 직접 붙여 넣은 절은 건드리지 않습니다.

```bash
mkdir -p <instance-dir>/tmp
T=<tool-dir>/skills/needs-human-operator/templates
nhctl config render "$T/agents-md-section.md" --set SCOPE='<적용할 프로젝트>' > <instance-dir>/tmp/agents-md-section.md
```

확인: 이 절을 적용한 워크스페이스에서 `nhctl whoami`가 그 워크스페이스의 Agent ID를 출력합니다. 거기서 에이전트 세션을 새로 열어 needs-human 절을
읽었는지 물어봅니다.

### 템플릿 채우기

`templates/`의 파일에는 `{{NAME}}` 자리가 있습니다. `nhctl config render`가 이 자리를 채웁니다.

| 자리 | 값 |
| --- | --- |
| `REPO`, `REPO_NAME`, `OWNER`, `BOARD`, `APP_SLUG`, `OPERATOR_AGENT`, `OPERATOR_BOT`, `HOURLY_DIR`, `WATCH_DIR` | 설정 값. `REPO`는 `owner/name`, `REPO_NAME`은 이름만입니다 |
| `LANGUAGE` | 운영 봇이 직접 쓰는 글의 언어(`operator.language`). 오너에게 보내는 알림, 기록 항목, 세션에 보내는 메시지, 이슈에 쓰는 설명이 해당합니다. 정하지 않으면 `language`의 언어입니다 |
| `DECISION_LINE`, `CONCLUSION_LINE`, `WAITING_LINE`, `MERGE_WORD`, `REQUEST_FIELDS`, `REQUESTED_BY`, `REQUESTED_BY_OWNER` | 스크립트와 사람이 찾는 정해진 문구. `language`의 언어로 채웁니다 |
| `AGENT_WAIT_MINUTES` | `watch.agent_wait.idle_minutes`. 전역 지침과 답을 기다리는 세션 감시가 같은 시간을 쓰게 합니다 |
| `TOOL_DIR`, `INSTANCE_DIR` | 도구 폴더와 인스턴스 폴더 |
| `PROJECT_OPTIONS`, `TOOL_PROJECT` | Registry에서 가져옵니다. 프로젝트들의 보드 옵션과, 운영 봇이 맡는 도구 프로젝트의 키입니다 |
| `SKILL_DIR` | `~/.agents/skills/needs-human-operator` |
| `ITEM` | `--set ITEM="<운영 봇이 기록을 남기는 항목, 예: item 7>"`. 항목이 없으면 `--set ITEM="this chat"` |
| `SCOPE` | `--set SCOPE='<적용할 프로젝트>'` |
| `INSTANCE_RULES` | `--set INSTANCE_RULES="..."`. 이 인스턴스에만 필요한 규칙이고, [선택 감시](watches.md) 두 개의 프롬프트에 들어갑니다. 비워 둘 수 없으므로 규칙이 없으면 없다고 적습니다 |

- 채우지 못한 자리가 있으면 아무것도 출력하지 않습니다. 그 자리의 이름을 알리고 1로 끝납니다.
- `language`나 `operator.language`를 바꾸면 모든 프롬프트와 전역 지침의 절을 다시 만듭니다. 세션이 영어나 한국어가 아닌 언어로 묻게 되면
  `watch.agent_wait.question_pattern`도 바꿉니다.
- 결과는 인스턴스 폴더의 `tmp/`에 둡니다. git이 무시하는 폴더입니다.

## 8. Orca 연결

이 연결은 [새 이슈](watches.md#새-이슈선택)와 [업스트림 저장소](watches.md#업스트림의-수정선택)를 보는 선택 자동화에만 필요합니다. 둘 다 쓰지 않으면 9단계로 넘어갑니다.

Orca 설정의 GitHub 연결에 오너 계정과 `<repo>`를 추가합니다. 연결을 확인하려면 운영 봇의 채팅에서 `orca bot connectors`를 실행해 달라고 합니다.
이 명령은 실행한 채팅의 봇이 쓰는 연결을 보여 줍니다.

**9단계의 webhook을 대신하지는 않습니다.** 봇들이 오너 계정으로 일하기 때문에, Orca의 GitHub 이벤트는 오너가 단 댓글이나 닫기, 라벨 변경으로는 시작되지 않습니다. 에이전트(App)의 댓글로는
시작됩니다. 그런데 이슈 저장소에서 중요한 것은 바로 오너의 댓글과 닫은 이슈입니다. 그래서 App이 이슈 이벤트를 Orca 자동화의 주소로 직접 보내게 합니다(9단계).

## 9. Webhook

### 자동화 만들기

이 단계와 10단계의 `orca automations create`는 자기 터미널이나 일반 세션, 봇의 Home Chat에서 실행합니다. 봇의 다른 채팅에서는 실행하지 않습니다([이유](install.md#어느-세션에서-할지)).

`$T`는 7단계에서, `$S`는 10단계에서 정합니다. 새 터미널을 열었으면 다시 정합니다. 에이전트는 호출할 때마다 새 셸을 쓸 수 있습니다. 그때는 같은 호출 안에서 명령보다 위에, 한 줄에 하나씩 이 값을 먼저 정합니다.

```bash
nhctl config render "$T/nh-webhook-prompt.md" --set ITEM="<항목>" > <instance-dir>/tmp/nh-webhook-prompt.md
orca automations create --bot "<bot>" --name "needs-human 오너 활동(webhook)" \
  --on 'webhook.call where="headers.x-github-event in issue_comment,issues" where="body.sender.login = <owner>" where="body.repository.full_name = <repo>" pick=headers.x-github-event,body.action,body.issue.number,body.comment.id,body.comment.created_at,body.sender.login subject-from=body.issue.number' \
  --runs-in new --results-to chat \
  --prompt "$(cat <instance-dir>/tmp/nh-webhook-prompt.md)" --json
```

- `where=` 세 개는 이벤트가 `issues`나 `issue_comment`이고, 보낸 사람이 오너이고, 저장소가 `<repo>`일 때만 실행하게 합니다.
- `pick=`은 실행에 넘길 필드입니다. 본문 전체는 봇 폴더의 파일에 남습니다.
- `subject-from=body.issue.number`는 실행이 끝나지 않은 동안 같은 이슈의 이벤트를 그 실행으로 모읍니다.
- `--runs-in new`는 실행마다 새 채팅을 엽니다. 결과는 봇의 Chat에 나옵니다(`--results-to chat`). 실행할 때마다, 끝난 지 1시간이 넘은 지난 실행의 채팅을 닫습니다. 기록은 Orca에 남습니다(`orca bot chats --all`).
  닫힌 채팅은 다시 열 수 있습니다. 제목을 바꿔 둔 채팅은 닫지 않습니다.
- 운영 봇이 기록을 남기는 항목에 실행을 묶으려면 `--item <번호>`를 더합니다.

확인: `orca automations show --id <자동화 ID> --json`에서 `on[0].where`가 세 개, `pick`이 여섯 개, `subjectFrom`이 `body.issue.number`,
`bot.runsIn`이 `new`입니다.

### 주소 복사

Orca에서 이 자동화 카드의 **Copy URL**로 주소를 복사합니다. 주소는 비밀번호처럼 다루고, App 설정 말고는 어디에도 붙여 넣지 않습니다. 주소가 새어 나갔으면 Orca의
webhook에서 **Rotate key…**를 고르고 새 주소를 App에 넣습니다.

### App에 webhook 넣기

1. `https://github.com/settings/apps/<app-slug>`의 General 페이지에서 Webhook을 찾습니다.
   - **Active**를 켭니다.
   - **Webhook URL**에 주소를 붙여 넣습니다.
   - **Webhook secret**은 넣지 않아도 됩니다. 넣지 않으면 주소를 아는 사람은 누구나 실행을 시작할 수 있습니다. 주소만으로는 시작하지 못하게 하려면 Orca의 webhook에
     서명 secret을 추가하고 여기에 같은 값을 넣습니다. 어느 쪽이든, 위조한 호출로 GitHub에서 일어나지 않은 일을 처리하게 만들 수는 없습니다. 운영 봇은 호출을 신호로만
     쓰고 이슈, 댓글, 라벨, 닫힘 상태는 GitHub에서 다시 읽습니다.
   - **Save changes**를 누릅니다.
2. 같은 App의 **Permissions & events**를 열고 Subscribe to events에서 **Issues**와 **Issue comment**를 켠 뒤 **Save changes**를 누릅니다.

### 확인

1. App 설정의 **Advanced** → Recent Deliveries에 `ping` 전송이 있고 응답이 200입니다.
2. 프로젝트 워크스페이스 밖에서 시험 이슈를 만들고, 오너 계정으로 "시험입니다. 받았으면 답해 주세요."처럼 질문하는 댓글을 답니다.
   ```bash
   nhctl --agent <operator-id> issue create --type discussion --project needs-human --priority P3 \
     --title "webhook 시험" --body "webhook 시험입니다. 할 일은 없습니다."
   ```
   - Recent Deliveries에 `issue_comment` 전송이 생기고 응답이 200입니다.
   - `orca automations runs --id <자동화 ID>`에 실행이 보입니다. `orca webhooks calls --hook <훅 ID>`는 도착한 호출의 목록을,
     `orca webhooks check --hook <훅 ID>`는 그중 필터에 맞은 수를 보여 줍니다. 훅 ID는 `orca webhooks list --bot <bot>` 출력의 `hookId`입니다.
3. 운영 봇이 이슈에서 시험 댓글에 답합니다. 이 시험 이슈는 운영 봇이 직접 등록한 것이라 다른 에이전트에게 전달하지 않고 바로 답합니다. 실제 이슈에서는 오너의 질문이면
   물어본 에이전트에게 전달하고, 결정이면 `decision relay`로 이슈를 닫습니다. 마지막으로 시험 이슈를 닫습니다:
   `nhctl --agent <operator-id> status set <번호> resolved --close-reason not-planned --body "webhook 시험 끝"`

필터를 바꿀 때는 저장하기 전에 `orca webhooks check --hook <훅 ID> --on '<새 --on 문자열>'`로 최근 호출 중 몇 개가 맞는지 봅니다. 같은 방법으로 지금 필터를 넣었을 때 예상한 수가
나오면 문법이 맞는 것입니다.

## 10. 1시간 점검과 감시

webhook이 놓친 것과 오너가 보드에서 옮긴 카드(개인 계정의 보드는 이벤트를 보내지 않습니다)가 있는지 정기 점검이 살핍니다. 보낸 작업 요청과 새 결정이 바꾼 것도 여기서 봅니다. 먼저 precheck
스크립트가 실행되고, 할 일이 있을 때만 운영 봇을 깨웁니다.

자동화의 precheck는 이름을 적은 감시만 돌립니다. 이 단계에서는 `request`, `decision`, `question` 감시가 들어가는 1시간 점검을 만듭니다. 감시마다 무엇을 알리는지, 결과와 오류가 어디에 남는지, 스크립트가 어떤 환경 변수를 쓰는지는
[watches.md](watches.md)에 있습니다.

### 1시간 점검

처음 한 번, 지금 상태를 비교 기준으로 저장합니다. 이 단계를 건너뛰면 `request`는 이미 진행 중인 요청을 모두 새것으로 알리고, `decision`은 비교 기준이 없다고 알립니다. 지금 있는 것은 이 뒤로 모두 처리한 것으로
보고 다시 알리지 않으므로, 먼저 무엇이 있는지 봅니다. `nhctl setup plan watches`가 목록을 보여 주고, `apply`는 목록이 그대로일 때만 비교 기준을 만듭니다. 손으로 하면 다음과 같습니다.

```bash
S=$HOME/.agents/skills/needs-human-operator/scripts
/usr/bin/python3 -I "$S/nh_request_watch.py" init --list
/usr/bin/python3 -I "$S/nh_decision_impact.py" init --list
```

- `"baseline": "fine"`이면 이 감시에는 이미 제대로 된 비교 기준이 있습니다. 아래에서 뺍니다. 새로 만들면 아직 기다리는 것을 잃습니다.
- `issues`가 처리한 것으로 치게 될 목록입니다. 하나씩 확인합니다. 감시는 가장 최근의 작업 요청 200개와 이슈 1,000개까지만 읽고, 이 목록도 같습니다. 이보다 많은 저장소라면 더 오래된 것 가운데 아직 기다리는 것이
  있는지 브라우저에서 찾아봅니다.
- 목록에 더 볼 것이 하나도 없을 때만 그 목록의 `hash`로 비교 기준을 만듭니다. 그 사이에 새로 들어온 것이 있으면 스크립트가 멈춥니다. 그때는 목록을 다시 봅니다. `--expect`를 빼면 새로 들어온 것을 알아채지
  못합니다.

```bash
/usr/bin/python3 -I "$S/nh_request_watch.py" init --expect <hash>
/usr/bin/python3 -I "$S/nh_decision_impact.py" init --expect <hash>
```

precheck를 시험합니다(self-update와 board sync를 실제로 실행합니다).

```bash
/usr/bin/python3 -I "$S/nh_watch_precheck.py" --name hourly --hourly request decision question; echo "exit code $?"
cat "${NH_HOURLY_DIR:-$(nhctl config get paths.hourly_dir)}/board-sync.json"
/usr/bin/python3 -I "$S/nh_hourly_attention.py" --list
```

precheck의 종료 코드가 0이면 봇을 깨우고 1이면 이번 실행을 건너뜁니다. 마지막 명령은 [watches.md의 기준](watches.md#1시간-점검이-하는-일)으로 오너의 댓글에 아직 답이 없는 열린 이슈의 번호를 출력합니다. 오너의 판단을 기다리는 이슈(Needs
Human)의 목록이 아닙니다.

자동화를 만듭니다.

```bash
nhctl config render "$T/nh-hourly-prompt.md" --set ITEM="<항목>" > <instance-dir>/tmp/nh-hourly-prompt.md
orca automations create --bot "<bot>" --name "needs-human 1시간 점검" \
  --trigger "FREQ=HOURLY;BYMINUTE=0" --timezone <IANA 시간대, 예: Asia/Seoul> \
  --precheck "/usr/bin/python3 -I $S/nh_watch_precheck.py --name hourly --hourly request decision question" \
  --precheck-timeout 180 --runs-in chat --results-to chat --missed-run-grace-minutes 720 \
  --prompt "$(cat <instance-dir>/tmp/nh-hourly-prompt.md)" --json
```

- `--precheck-timeout 180`: self-update와 board sync를 하고 열린 이슈마다 한 번씩 조회하기에는 기본값 60초가 짧습니다.
- Orca는 precheck가 이 시간을 넘기면 봇을 깨우지 않고 건너뜁니다. 그래서 `nh_watch_precheck.py`는 그보다 이른 `--budget`(기본 150초)에서 스스로 멈추고 운영 봇을 깨웁니다. 이슈가 많아져
  제한 시간을 자꾸 넘기면 두 값을 함께 늘리고, `--budget`은 언제나 `--precheck-timeout`보다 짧게 둡니다.
- `--runs-in chat`: 모든 실행이 봇의 Chat 하나에서 이어집니다. 봇을 왜 깨웠고 그동안 무엇을 했는지 그곳에서 봅니다.

확인: `orca automations runs --id <자동화 ID>`에서 할 일이 없던 시각은 `skipped_precheck`로 나옵니다. `orca automations run --id <자동화 ID>`는 precheck를 건너뛰고 바로 시작하므로
프롬프트를 시험할 때 씁니다. 이미 꺼낸 감시 결과는 다시 나오지 않지만, board sync 결과는 다음 점검까지 `<hourly-dir>`에 남아 있습니다. 그러니 지난 점검이 이슈의 라벨을 바꾸지 않았을 때
시험합니다.

### 답을 기다리는 세션(선택)

세션이 오너에게 묻고 오래 기다리면 그 질문을 이슈로 등록하게 합니다. `nhctl setup plan automations --with agent-wait`로도 만들 수 있습니다. 동작 방식과 명령은 [watches.md](watches.md#답을-기다리는-세션선택)에 있습니다.

### 프로젝트 이슈의 변경(선택)

작업 중인 이슈가 바뀌면 그 일을 맡은 세션에 알립니다. 아래 두 가지도 이 자동화를 함께 씁니다. 명령은 [watches.md](watches.md#프로젝트-이슈의-변경선택)에 있습니다.

### 새 이슈(선택)

프로젝트 저장소에 올라온 새 이슈를 오너에게 알리거나 조율 세션에 넘깁니다. 명령은 [watches.md](watches.md#새-이슈선택)에 있습니다.

### 업스트림의 수정(선택)

다른 저장소의 수정을 기다리던 작업을, 수정이 들어오면 이어 가게 합니다. 명령은 [watches.md](watches.md#업스트림의-수정선택)에 있습니다.

## 11. 전체 흐름

9단계와 10단계의 확인만으로는 답이 프로젝트까지 가는지 알 수 없습니다. 그래서 마지막에 질문 하나를 처음부터 끝까지 보내 봅니다. 프로젝트 에이전트의 세션을 새로 열고 [명령으로 보는 예](how-it-works.md#명령으로-보는-예)처럼 질문을 등록하게 합니다.
댓글로 답합니다. 이슈가 Decided로 닫히고 그 세션에 답이 도착하면 설치가 제대로 된 것입니다.
운영 봇이 없으면 7단계 다음에 바로 합니다. 그 세션에 답했다고 알려 주면 에이전트가 답을 기록하고 이슈가 Decided로 닫힙니다.

그 사이에 일어나는 일과 자동으로 전달되지 않는 경우는 [how-it-works.md](how-it-works.md)에 있습니다.

## 12. 프로젝트 추가하기

1~8번 항목은 [operations.md의 "프로젝트 추가하기"](operations.md#프로젝트-추가하기)에 있습니다.

## 13. 문제 해결

증상별 표는 [operations.md의 "문제 해결"](operations.md#문제-해결)에 있습니다.

## 14. needs-human 지우기

무엇을 어떤 순서로 지우는지는 [operations.md의 "needs-human 지우기"](operations.md#needs-human-지우기)에 있습니다.
