<!-- Translated from docs/manual/en/setup.md, SHA-256 13d7a77e0d264ffe8c65041087d468f1291fcc94509605db3e3112807686a7ae -->

# needs-human 처음 구성하기

needs-human을 손으로 구성하는 순서입니다. 단계마다 확인 방법을 적었습니다. 그 뒤에는 전체가 함께 동작하는 방식, 프로젝트를 추가하는 방법, 문제가 생겼을 때 볼 것, 지우는 방법이 있습니다. 설계와 규칙은
[design.md](../../design.md)(영어), nhctl 명령은 [commands.md](commands.md), 운영 절차는 `skills/`의 스킬에 있습니다.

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
| `<항목>` | 운영 봇이 기록을 남기는 Orca 항목. 9단계 전에 봇의 대화에서 `orca bot item add --title "needs-human 기록"`으로 만듭니다. 항목을 두지 않으면 9단계와 10단계의 `<항목>`에 `this chat`을 적습니다 | `operator.log_item`(선택) | `item 7` |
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
(7, 9, 10단계).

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
- 프로젝트를 추가할 때는(12단계) 7번의 내용을 에이전트에게 직접 알려 줍니다. `orca orchestration send`는 Orca가 있어야 쓸 수 있습니다.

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
    있어야 합니다. 프로젝트 항목은 [12단계](#12-프로젝트-추가하기)를 봅니다.
  - 두 Registry 파일에서 시범 프로젝트의 이름은 `example`입니다. 자리표시자가 아니라 보통 값이어서, 그대로 두어도 알려 주는 것이 없습니다. `key`, `name`,
    `label`(`project:<key>`), `board_option`, `project`와 모든 Agent ID(`<key>:claude:main`, `coordinator`와 `writer`에 적힌 것도)에서 `<key>`로 바꿉니다. `terminal_title`,
    `orca.repo`, `orca.root`, `orca.workspaces`에는 Orca에서 쓰는 값을 적습니다. 세션이 하나뿐이면 두 번째 에이전트(`example:claude:api`)와 그 워크스페이스 `api`를
    지웁니다. Codex라면 Agent ID가 나오는 곳마다, 그리고 `engine`에 `claude` 대신 `codex`를 적습니다. 프로젝트의 `repositories`와 `write_back`은 선택입니다. 지우거나, 실제로 있는 저장소만 남깁니다. 운영 봇은 남긴 저장소의 머지된 PR을 읽습니다(12단계의 8번). 2단계와 3단계에서 같은 이름으로 라벨과 보드 옵션을 만듭니다.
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

**갱신.** `nhctl self-update`는 도구 폴더를 `origin/release`로, 이어서 인스턴스 폴더를 `origin/main`으로 fast-forward합니다. 도구가 따를 브랜치는
설정 `update.tool_branch`로 바꿉니다. 폴더가 그 브랜치에 있고 추적 중인 파일에 바뀐 내용이 없을 때만 갱신합니다. 한쪽이 거절돼도 다른 쪽은
갱신합니다. 하나라도 거절되면 이유를 알리고 1로 끝납니다. 운영 봇이 도구나 이슈 저장소의 머지를 확인한 직후와 매시간 `board sync` 전에 실행합니다.

**갱신 알림.** `config`와 `setup`을 뺀 다른 명령은 폴더마다 한 시간에 한 번까지 `git fetch`를 실행하고, 명령 한 번에 많아야 폴더 하나를 fetch합니다. 명령을 실행할 때마다 두 폴더를 각각 마지막으로 fetch한 상태와 비교합니다. 뒤처진 폴더마다 stderr에
`nhctl is behind the remote (commits: N)`이나 `The instance folder is behind the remote (commits: N)`을 한 줄씩 씁니다. 에이전트는 직접 pull하지 않고 하던 일을
계속합니다. `NHCTL_NO_UPDATE_CHECK=1`이면 확인하지 않습니다.

**보드 즉시 반영.** 이슈를 만들거나 라벨, 상태를 바꾼 명령은 끝날 때 그 이슈의 보드 항목을 맞추고, 비교 기준(`board-sync.json`)에서 그 항목도
고칩니다. 오너가 카드를 옮겼는데 아직 라벨에 옮겨지지 않았으면 미루고 `board sync`에 맡깁니다. 실패하거나 미루면 stderr에 한 줄을 쓰고 명령은
성공합니다. `NHCTL_NO_BOARD_SYNC=1`이면 하지 않습니다.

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
- 이 절은 오너가 승인한 PR을 그 PR을 만든 에이전트가 머지하게 합니다. 머지를 직접 하려면 자기 규칙을 한 줄 더하고([install.md의 5단계](install.md#5-감시-스킬-지침)), 조율 세션에 보내는 메시지(12단계의 7번)에도 똑같이 적습니다.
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
| `INSTANCE_RULES` | `--set INSTANCE_RULES="..."`. 이 인스턴스에만 필요한 규칙이고, 10단계의 프롬프트 두 개에 들어갑니다. 비워 둘 수 없으므로 규칙이 없으면 없다고 적습니다 |

- 채우지 못한 자리가 있으면 아무것도 출력하지 않습니다. 그 자리의 이름을 알리고 1로 끝납니다.
- `language`나 `operator.language`를 바꾸면 모든 프롬프트와 전역 지침의 절을 다시 만듭니다. 세션이 영어나 한국어가 아닌 언어로 묻게 되면
  `watch.agent_wait.question_pattern`도 바꿉니다.
- 결과는 인스턴스 폴더의 `tmp/`에 둡니다. git이 무시하는 폴더입니다.

## 8. Orca 연결

이 연결은 새 이슈와 업스트림 저장소를 보는 선택 자동화(10단계)에만 필요합니다. 둘 다 쓰지 않으면 9단계로 넘어갑니다.

Orca 설정의 GitHub 연결에 오너 계정과 `<repo>`를 추가합니다. 연결을 확인하려면 운영 봇의 채팅에서 `orca bot connectors`를 실행해 달라고 합니다.
이 명령은 실행한 채팅의 봇이 쓰는 연결을 보여 줍니다.

**9단계의 webhook을 대신하지는 않습니다.** 봇들이 오너 계정으로 일하기 때문에, Orca의 GitHub 이벤트는 오너가 단 댓글이나 닫기, 라벨 변경으로는 시작되지 않습니다. 에이전트(App)의 댓글로는
시작됩니다. 그런데 이슈 저장소에서 중요한 것은 바로 오너의 댓글과 닫은 이슈입니다. 그래서 App이 이슈 이벤트를 Orca 자동화의 주소로 직접 보내게 합니다(9단계).

## 9. Webhook

### 자동화 만들기

이 단계와 10단계의 `orca automations create`는 자기 터미널이나 봇의 Home Chat에서 실행합니다. 봇의 다른 채팅에서 만든 자동화는 `--runs-in new`를 주어도 그 채팅에서
실행됩니다.

`$T`는 7단계에서, `$S`는 10단계에서 정합니다. 새 터미널을 열었으면 다시 정합니다.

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
- 점검은 결과를 먼저 쓰고 상태를 나중에 저장합니다. 그 사이에 멈추면 다음 점검이 같은 변경을 다시 알립니다.
- 실패한 감시를 직접 다시 돌릴 때는 `--name retry`와 그 감시의 이름만 적습니다.
- `<watch-dir>/last-run-<감시>.json`에서 감시가 마지막으로 끝난 시각, 종료 코드, 걸린 시간을 봅니다.

### 1시간 점검

`nh-hourly-precheck.sh`가 하는 일:

1. `nhctl self-update --json`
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

precheck의 종료 코드가 0이면 봇을 깨우고 1이면 이번 실행을 건너뜁니다. 마지막 명령은 위의 기준으로 오너의 댓글에 아직 답이 없는 열린 이슈의 번호를 출력합니다. 오너의 판단을 기다리는 이슈(Needs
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
- `question` 감시는 점검할 때마다 열린 이슈의 댓글을 모두 읽습니다. `issue comment --forwarded-to`로 표시한 것만 따라가므로, 표시 없이 전달한 예전 질문은 보지 않습니다.
- `--runs-in chat`: 모든 실행이 봇의 Chat 하나에서 이어집니다. 봇을 왜 깨웠고 그동안 무엇을 했는지 그곳에서 봅니다.

확인: `orca automations runs --id <자동화 ID>`에서 할 일이 없던 시각은 `skipped_precheck`로 나옵니다. `orca automations run --id <자동화 ID>`는 precheck를 건너뛰고 바로 시작하므로
프롬프트를 시험할 때 씁니다. 이미 꺼낸 감시 결과는 다시 나오지 않지만, board sync 결과는 다음 점검까지 `<hourly-dir>`에 남아 있습니다. 그러니 지난 점검이 이슈의 라벨을 바꾸지 않았을 때
시험합니다.

### 답을 기다리는 세션(선택)

프로젝트 에이전트가 세션에서 오너에게 묻고 오래 기다리면, 이 감시가 그 질문을 이슈로 등록하게 합니다. 무엇을 볼지는 Registry가 정합니다. 등록된 워크스페이스가 있는 에이전트의 프로젝트마다
`orca.repo`에 적힌 저장소의 워크스페이스를 모두 봅니다. `orca.repo`가 없으면 등록한 폴더와 그 아래만 봅니다. 전역 지침(7단계)의 규칙과 같은 시간을 씁니다.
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

### 프로젝트 이슈의 변경(선택)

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

### 새 이슈(선택)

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

- Orca의 GitHub 앱을 설치한 저장소만 볼 수 있습니다(8단계). 자동화 하나로 여러 프로젝트의 저장소를 봅니다. 업스트림으로 등록한 저장소는 뺍니다.
- 오너 계정으로 연 이슈는 이벤트를 만들지 않습니다. 에이전트 세션이 그 계정으로 이슈를 많이 열기 때문에, 프롬프트도 그런 이슈는 넘기지 않습니다.
- `--runs-in chat --results-to chat`을 꼭 적습니다. 적지 않으면 이벤트로 시작한 자동화가 GitHub 이슈에 댓글로 답할 수 있습니다.
- `pr`을 쓰면 위의 프로젝트 이슈 변경 감시도 켭니다. 넘긴 이슈를 그 감시에 더해, 요구 사항이나 댓글이 바뀌면 맡은 세션이 알게 합니다.
- 처리 순서와 넘기지 않는 이슈(닫힘, 중복, 이미 진행 중, 다른 사람에게 배정됨)는 스킬 `needs-human-operator`의 `references/new-issues.md`에 있습니다.

### 업스트림의 수정(선택)

프로젝트가 다른 저장소의 수정을 기다릴 때, 수정이 들어오면 기다리던 작업을 바로 이어 가게 합니다. 저장소는 `registry/projects.yaml`의 `upstreams`에 적습니다(12단계).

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

## 11. 전체 흐름

9단계와 10단계의 확인만으로는 답이 프로젝트까지 가는지 알 수 없습니다. 그래서 마지막에 질문 하나를 처음부터 끝까지 보내 봅니다. 프로젝트 에이전트의 세션을 새로 열고 [README의 예](../../../README.ko.md#간단한-예)처럼 질문을 등록하게 합니다.
댓글로 답합니다. 이슈가 Decided로 닫히고 그 세션에 답이 도착하면 설치가 제대로 된 것입니다.
운영 봇이 없으면 7단계 다음에 바로 합니다. 그 세션에 답했다고 알려 주면 에이전트가 답을 기록하고 이슈가 Decided로 닫힙니다.

```text diagram
오너가 하는 일
 ├─ 이슈에 댓글을 달거나 닫음 ─→ App webhook ─→ Orca 자동화(where: 오너, 이 저장소)
 │                                      └→ 운영 봇 실행(이슈마다 한 번에 하나)
 └─ 보드에서 카드를 옮김 ─→ (이벤트 없음) ─→ 1시간 점검의 precheck: `board sync`가 라벨에 옮김
                                          └→ 바뀐 것이 있거나 답 없는 댓글이 있으면 운영 봇 실행

에이전트가 nhctl로 쓰는 것(새 이슈, 라벨, 상태)
 └─ 명령이 끝날 때 보드 항목을 맞춤(오너의 `gh`) ─→ 못 맞춘 것은 1시간 점검의 `board sync`가 맞춤

운영 봇
 1. `board sync`로 라벨과 보드를 맞춘다
 2. 오너가 한 일을 GitHub에서 다시 읽는다
    - 열린 Decision이나 Approval에 단 답 ─→ 오너의 말을 인용하는 `nhctl decision relay --comment`로 닫는다
      다른 실행이 이미 기록한 답이면 여기서 끝낸다. 그 실행이 도중에 멈췄거나 오너가 직접 기록했으면 결정이 전달됐는지
      알 수 없으므로 계속한다
    - 질문이나, 결정이 아닌 지시 ─→ 에이전트에게 전달하고 `--forwarded-to`로 표시한다
    - 뜻이 분명하지 않음 ─→ 이슈에서 오너에게 묻는다
 3. 물어본 에이전트나 작업 요청을 맡은 에이전트를 찾는다
    - nhctl로 만든 이슈: 이슈 머리말의 `Agent`
    - 양식으로 만든 이슈: 양식의 "Requested by"(한국어 양식은 "요청한 에이전트")
    - 작업 요청: 마지막 배정 기록이나 수락 기록. 없으면 운영 봇이 직접 처리한다
    → `registry/agents.yaml`(워크스페이스, 터미널 제목)과 `registry/projects.yaml`(경로) → `orca terminal list`
    → 결정이면: `nh_decision_impact.py claim`(전송권) → `orca orchestration send` → `nh_decision_impact.py forwarded`
 4. `nhctl issue related`로 관련 이슈를 본다. 전제나 선택지가 바뀌었으면 그 이슈에 메모를 남기고 그 에이전트에게
    질문을 고치게 한다
 5. 남은 오너 댓글을 찾는다: `nh_hourly_attention.py --list`

물어본 에이전트
 - 결정을 받으면 할 일을 한다(결정은 이슈 저장소에 남는다. 프로젝트 저장소에는
   오너가 요청할 때만 쓴다)
 - 질문을 받으면 `nhctl issue comment --reply-to`로 이슈에서 답한다
```

**중복 전달을 막는 방법.** 운영 봇은 열린 이슈의 오너 댓글을 처리하면 이슈를 닫는 전달 기록이나 nhctl 댓글을 남깁니다. 그러면 이슈의 마지막 댓글이 오너의 것이 아니게 되어 1시간 점검이 다시 고르지 않습니다. (닫힌 Decision과 Approval에 나중에 달린 댓글은 아래의 `decision` 감시를 봅니다.)
점검은 시각이 아니라 이 상태를 기준으로 봅니다. 시각을 기준으로 하면 그 사이에 다른 이슈에 달린 오너의 답을 건너뛸 수 있습니다.

그래도 두 실행이 같은 댓글을 동시에 볼 수 있습니다.

- 1시간 점검은 쓰거나 고친 지 10분이 안 된 댓글을 고르지 않습니다.
- `nhctl decision relay`는 이슈마다 잠금을 걸고 같은 답을 한 번만 기록합니다. 두 번째 실행에는 이미 기록됐다고 알려 줍니다.
- `nh_decision_impact.py claim`으로 전송권을 얻은 실행만 결정을 전달합니다. 아무도 확인하지 않은 더 늦은 오너 댓글이 있거나, 이슈가 다시 열렸거나, nhctl로 만들지 않은 이슈에서 결정을 받을 에이전트가 누구인지 분명하지 않으면 전송권을 주지 않습니다.
  마지막 경우에는 운영 봇이 누가 받아야 하는지 확인해 `claim <번호> --to <Agent ID>`를 실행합니다.
- 질문이나 지시에는 이런 잠금이 없습니다. 운영 봇은 먼저 보내고 나서 이슈에 `--forwarded-to`로 표시합니다. 그 사이에 두 실행이 겹치거나 실행이 멈추면 에이전트가 같은 내용을 두 번 받을 수 있습니다.

**전달되지 않은 결정을 찾는 방법.** 실행이 결정을 기록한 뒤 전달하기 전에 멈출 수 있습니다. 1시간 점검의 `decision` 감시는 세 경우에 운영 봇을 깨웁니다. 물은 에이전트에게 알려야 하는
결정인데 기록한 지 `watch.decision.grace_minutes`(기본 20분)가 지나도록 전달 표시가 없는 경우, 기록을 쓰다 멈춘 경우, 결정 뒤에 오너가 댓글을 쓰거나 고친 경우입니다. 전달 표시는 `init`으로 비교 기준을 저장한 뒤(10단계)에 기록했거나 전송권을 얻은 결정에서만 확인합니다.

한계:

- 1시간 점검이 열린 이슈에서 찾는 것은 10단계에 적은 댓글뿐입니다. sync가 쓴 댓글을 뺀 마지막 댓글과, 그 뒤에 오너가 고친 댓글입니다. 이벤트가 유실된 댓글 뒤에 점검 전까지 다른 사람이 댓글을 달면 찾지 못합니다. 오너의 댓글에 아무 반응이 없으면 App의
  Recent Deliveries에서 Redeliver로 이벤트를 다시 보내거나(GitHub는 3일 동안 허용합니다), 운영 봇에게 이슈 번호를 알려 줍니다.
- 감시는 만든 시각이 최근인 것부터 정해진 수만 읽습니다. `request`는 작업 요청 200개, `decision`은 이슈 1,000개, `issue`는 `add-repo`로 등록한 저장소마다 이슈 500개와 머지된 PR 50개입니다. 그보다 오래된
  것의 변화는 알리지 않습니다. 오래됐지만 중요한 이슈는 `add`로 번호를 등록하면 `issue`가 점검할 때마다 읽습니다. 열린 작업 요청 전체는 `nhctl issue list --type request --state open --limit 0`으로, 결정 하나는 `nhctl decision show <번호>`로 봅니다.
- 잠금, 진행 상태, 전송권, 전달 표시는 이 컴퓨터의 상태 폴더에 있습니다. 운영 봇은 한 컴퓨터에서만 실행합니다.
- 결정을 보낸 직후 표시하기 전에 실행이 멈추면 같은 결정을 한 번 더 보낼 수 있습니다. 이때 감시는 그 결정을 `claim_expired`와 함께 알립니다. 다시 보내기 전에 에이전트의 세션을 읽습니다. 메시지가 이미 있으면 보냈다는 표시만 남깁니다(`nh_decision_impact.py forwarded`, 스킬 `needs-human-operator`의
  `references/owner-actions.md`). 전달 순서도 보장되지 않습니다. 그래서 받은 에이전트는 행동하기 전에 `nhctl decision show`로 지금 유효한 기록을 확인합니다.
- 닫힌 이슈에서 전달한 질문은 `question` 감시가 따라가지 않습니다. 운영 봇이 봇 항목을 만들어 두고 실행될 때마다 답이 왔는지 확인합니다.

**관련 이슈.** 결정 하나가 다른 열린 이슈의 전제나 선택지를 바꿀 수 있습니다. 에이전트는 이슈를 등록할 때 `--blocked-by`와 `--related`로 이런 관계를 남깁니다. 운영 봇은 결정마다
`nhctl issue related <번호> --json`으로 의존성, 관련 이슈, 언급을 모두 다시 봅니다. 바뀐 것이 있으면 그 이슈에 메모를 남기고 물어본 에이전트에게 질문을 고치게 합니다. 오너의 말이 그 이슈에도 분명히 답이 될 때만
그 이슈에도 전달 기록을 남깁니다.

**작업 요청.** 오너가 양식으로 연 작업 요청은 webhook으로, 에이전트가 nhctl로 등록한 요청은 1시간 점검에서 운영 봇이 알게 됩니다. 양식으로 연 요청은 Draft로 시작합니다. 운영 봇은 프로젝트를 확인하고 초안을 요청의
구조에 맞게 고칩니다(`issue edit`). 구조만 바꿨으면 Ready로 둡니다. 해석을 더했으면 먼저 그 부분만 오너에게 묻고(Needs Human), 답을 받은 뒤 Ready로 둡니다. 그다음 받을 에이전트를 골라 `nhctl request route`로 기록하고 그 세션에 요청을 넘깁니다. 에이전트가 등록한 요청은
Ready로 시작합니다. 받을 에이전트는 Ready일 때 `nhctl request accept`로 받아 일하고, 결과와 링크를 남겨 Resolved로 닫습니다. 진행 중인데 오래 바뀌지 않은 요청은 1시간 점검 결과에 나옵니다.

**오너가 에이전트 세션에서 바로 답했을 때.** Decision이나 Approval에 명시적으로 답한 것이면, 답을 받은 에이전트가 곧바로 `nhctl decision relay`로 기록합니다(스킬 `needs-human-agent`). 다른 에이전트가 물은
질문이었으면 운영 봇이 그 에이전트에게 결정을 전달합니다. 에이전트는 다른 프로젝트의 이슈에 쓸 수 없습니다. 자기가 물은 질문이라도 도구 프로젝트로 옮긴 뒤에는 마찬가지입니다. 이때는 오너에게 이슈에 댓글로 답해 달라고 하고, 운영 봇이 기록합니다. 작업 요청에는 전달 기록을 쓰지 않습니다. 요청을 맡은 에이전트가 오너의 말을 적어 In Progress로 되돌리고, 오너가 취소했으면 닫습니다.

**답을 받을 세션이 없을 때.** 물어본 에이전트에 맞는 실행 중인 세션이 없거나 둘 이상이면, 운영 봇은 추측하지 않고 보내지 않습니다. 그 사실을 이슈에 남기고 오너에게 알립니다. 답은 이슈에 남아 있으므로, 나중에 시작한 세션이
`nhctl decision show`로 읽을 수 있습니다.

## 12. 프로젝트 추가하기

에이전트가 하나인 프로젝트라면 `nhctl setup plan project`가 1, 2, 3, 5번을, `plan forms`가 4번을, `plan rules`가 6번을 합니다([install.md의 "나중에 바꾸기"](install.md#나중에-바꾸기)). 7번과 8번, 그리고 표에 있는 옵션은 직접 합니다.

손으로 할 때는 이슈 저장소를 따로 clone한 폴더나 인스턴스 폴더의 새 브랜치에서 아래 파일을 고칩니다. nhctl은 인스턴스 폴더에 지금 있는 파일을 그대로 읽습니다. 따로 clone한 폴더에서 고칠 때는
작업할 터미널에서 먼저 `export NHCTL_INSTANCE_DIR=<그 폴더의 절대 경로>`를 실행합니다. 그러면 아래의 확인 명령과 5단계의 명령이 그 폴더를 읽습니다. 양식도 그 폴더에 써야 하므로 5단계의 `<instance-dir>`에
그 경로를 씁니다. 끝나면 `unset NHCTL_INSTANCE_DIR`을 실행합니다.

1. `registry/projects.yaml`에 프로젝트를 추가합니다. 키, 라벨, 보드 옵션, 조율 세션(`coordinator`), 저장소, `write_back`(오너가 요청할 때 결론을 쓸 저장소와 쓰는 에이전트), Orca 저장소와 워크스페이스 경로를 적습니다.
   필요하면 아래 옵션을 더합니다. 적지 않으면 기본값을 씁니다. 값이 틀리면 nhctl이 멈추고 이유를 알립니다. `nhctl projects`로 결과를 봅니다.

   | 옵션 | 뜻 | 기본값 |
   | --- | --- | --- |
   | `repositories[].new_issues` | 묻지 않고 새 이슈를 어디까지 진행할지(`report`, `pr`). 10단계의 "새 이슈"를 봅니다 | `report` |
   | `repositories[].merge_audit_authors` | 머지 감사(머지된 PR에 승인 기록이 있는지 운영 봇이 확인하는 일, 8번)가 볼 PR을 올린 GitHub 로그인. 다른 사람들이 자기 PR을 직접 머지하는 저장소에서, 승인 기록이 필요한 계정만 적습니다. 사람 계정만 받습니다. 실제로 있는 계정인지는 확인하지 않습니다 | 모든 PR |
   | `repositories[].merge_audit_exceptions` | 승인 기록 없이 머지됐어도 머지 감사가 알리지 않을 PR. 바뀐 파일(`paths`, `except_paths`)과 조건(`condition`)을 적습니다. 머지할 권한을 주는 것은 아닙니다 | 없음 |
   | `upstreams[]` | 프로젝트가 수정을 기다리는 저장소와, 무엇을 고쳐진 것으로 볼지. 10단계의 "업스트림의 수정"을 봅니다 | 없음 |

2. `registry/agents.yaml`에 에이전트를 추가합니다. ID `<key>:<engine>:<role>`, 에이전트가 맡은 일 한 줄(`description`, 운영 봇이 작업 요청을 받을 에이전트를 고를 때 읽습니다), 워크스페이스 키, 터미널 제목,
   권한(`[create, comment, edit, accept, triage, resolve, relay]`)을 적습니다. 세션 하나를 `coordinator`와 `write_back.writer`로 정합니다. 세션이 하나뿐인 프로젝트는 그 세션이 둘을 다 맡으므로 세션을 더 만들
   필요가 없습니다.
3. 라벨 `project:<key>`를 만듭니다(2단계의 명령). 보드의 웹 페이지에서 Project 필드에 옵션을 더합니다. 옵션 이름은 프로젝트의 `board_option` 값, 곧 `project:`를 뺀 `<key>`입니다.
4. 이슈 양식을 다시 만듭니다(5단계의 "이슈 양식 만들기". 끝에 있는 커밋은 하지 않습니다. 5번에서 함께 커밋합니다). `nhctl config check`가 양식의 선택지를 Registry와 비교합니다.
5. 이 변경을 이슈 저장소에 PR로 올려 머지합니다. 그 뒤 운영 봇이 `nhctl self-update`를 실행합니다. 인스턴스 폴더의 브랜치에서 고쳤으면 먼저 `main`으로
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

## 13. 문제 해결

| 증상 | 확인할 것과 할 일 |
| --- | --- |
| 오너가 댓글을 달았는데 실행이 시작되지 않는다 | App의 Advanced → Recent Deliveries에서 전송과 응답 코드를 봅니다. 전송이 없으면 webhook이 Active인지, URL과 Subscribe to events의 이벤트가 맞는지 확인합니다. 응답이 200인데 실행이 없으면 `orca webhooks check --hook <훅 ID>`로 호출이 `where=` 필터(보낸 사람의 로그인, 저장소 이름, 이벤트 헤더)에 맞았는지 봅니다. 원인을 고친 뒤 Redeliver로 이벤트를 다시 보냅니다. 1시간 점검도 놓친 댓글을 찾지만, 모두 찾지는 못합니다(11단계의 "한계"). |
| Orca의 GitHub 이벤트가 오너의 행동으로 시작되지 않는다 | Orca가 원래 그렇게 동작합니다. 오너의 행동은 App의 webhook으로 받습니다(8단계와 9단계). |
| `nhctl self-update`가 거절한다 | `nhctl self-update --json` 출력의 `checkouts`에 폴더와 `reason`이 있습니다. 정해진 브랜치(도구는 `release`, 인스턴스는 `main`)가 아니거나, git에 있는 파일이 바뀌었거나, fast-forward할 수 없거나, git이 그 폴더를 다른 저장소의 일부로 보는 경우입니다. 운영 봇은 로컬 변경을 지우거나 되돌리지 않고 오너에게 알립니다. |
| Claude Code의 자동 권한 검사가 전달받은 결정을 거절한다 | auto 모드는 다른 에이전트가 전한 오너의 결정을 오너의 지시로 보지 않습니다. 우회하거나 다른 에이전트에게 넘기지 않습니다. 오너가 그 세션에서 직접 지시합니다. 허용 규칙을 더해 검사를 약하게 만들지 않습니다. 승인된 PR의 머지는 12단계를 봅니다. |
| webhook 주소가 바뀌었다(자동화를 다시 만들었거나 키를 교체함) | 카드의 Copy URL로 새 주소를 복사해 App의 webhook 설정에 넣고 저장합니다. Recent Deliveries의 Redeliver나 시험 댓글로 응답이 200인지 확인합니다. 그동안 실패한 이벤트도 Redeliver로 다시 보냅니다. |
| 운영 봇이 `error.txt` 때문에 깨어난다 | 끝나지 못한 감시가 있습니다. `<watch-dir>/<감시>/error.txt`의 종료 코드와 출력을 봅니다. "the time limit was exceeded"면 10단계의 `--budget`을 봅니다. "The lock was not free"면 다른 실행과 겹친 것이고 다음 점검이 다시 합니다. "Could not read the state file"이면 거기 적힌 파일의 권한이나 내용을 고칩니다. 비교 기준과 아직 꺼내지 않은 결과를 덮어쓰지 않으려고 그 감시만 멈춘 것입니다. `precheck/<자동화>/error.txt`가 있으면 `nhctl config show`가 되는지 확인하고 자동화의 precheck 명령을 봅니다. 감시가 다시 정상으로 끝나면 파일은 지워집니다. |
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
| 명령이 ID를 "is a former ID"라고 알린다 | `registry/agents.yaml`의 `aliases`에 있는 예전 ID라 그대로 동작합니다. 메시지의 `Use` 뒤에 나온 ID를 `--agent`에 쓰면 알림이 사라집니다. 운영 봇의 ID이면 자동화의 프롬프트를 다시 만듭니다(9단계와 10단계). |
| 보드와 라벨이 다르다 | `nhctl --agent <operator-id> board sync --dry-run`으로 무엇이 바뀌는지, 보드와 라벨 가운데 어느 쪽이 바뀌는지 봅니다. 맞으면 `board sync`를 실행합니다. |

## 14. needs-human 지우기

1. nhctl을 쓸 수 있을 때, 이 설치에 속한 것을 적어 둡니다.
   - `nhctl setup status webhook`과 `nhctl setup status automations`에 자동화의 ID가 나옵니다. 설정에 `operator.bot`이 있을 때만 나옵니다. 10단계에서 손으로 만든 선택 자동화는 이 목록에 없습니다. 전체는 `orca automations list`로 봅니다.
   - `nhctl config show`에 `paths.state_dir`, `paths.hourly_dir`, `paths.watch_dir` 폴더, Keychain 항목의 서비스 이름과 계정(`github_app.keychain`), `paths.rules_files`의 파일이 나옵니다.
   - 다음 둘은 조건이 맞을 때만 이 설치의 것입니다. `~/.config/needs-human/instance` 파일은 `<instance-dir>`이 적혀 있을 때, `~/.local/bin/nhctl` 링크는 `<tool-dir>` 안을 가리킬 때입니다. 둘 다 확인합니다.
   - `~/.config/needs-human/setup.lock`은 이 사용자의 모든 설치가 함께 쓰는 파일이라 그대로 둡니다. 보통은 빈 파일이지만, 설치 명령을 쓰기 전부터 다른 용도로 있던 파일일 수도 있습니다.
   - 이 사용자에게 시험용 같은 다른 설치가 있으면 그 설정과 비교합니다. 둘이 함께 쓰는 폴더, Keychain 항목, 봇, 도구 폴더는 지우지 않습니다.
2. 적어 둔 ID의 자동화를 Orca에서 지우고, App의 webhook 설정을 지웁니다. 봇은 이 용도로만 만들었을 때만 지웁니다.
3. 전역 지침에서 `<repo>`의 needs-human 절을 뺍니다. `nhctl setup plan rules`로 넣은 절은 `<!-- needs-human rules: <repo> -->` 줄부터
   `<!-- end of needs-human rules: <repo> -->` 줄까지입니다. 스킬 링크를 지웁니다: `<tool-dir>/skills/install.sh --uninstall`(6단계에서 `--source`를
   줬으면 똑같이 줍니다)
4. App 설치를 지우고 App을 삭제합니다(GitHub Settings → Developer settings → GitHub Apps → Edit → Advanced). Keychain에서 키를 지웁니다:
   `security delete-generic-password -a <keychain-account> -s <keychain-item>`. 값은 1번에서 적은 것을 씁니다
5. 1번에서 확인한 것 가운데 이 설치만 쓰는 것을 전체 경로로 하나씩 지웁니다. 폴더 세 개, 파일, 링크, 도구 폴더입니다. 다른 파일도 있는 폴더를 골라 썼으면 needs-human의 파일만 지웁니다. 상태 폴더에는 `nhctl setup`의 기록과, 고치기 전
   전역 지침의 사본(`setup/backup`)도 있습니다.
6. 이슈 저장소와 보드에는 결정 기록이 있습니다. 그대로 두거나, 저장소를 보관(archive)하거나, GitHub에서 둘 다 지웁니다. 인스턴스 폴더는 이 저장소의 checkout일 뿐입니다. 지우기
   전에 이 폴더에만 있는 파일과 커밋이 있는지 `git status --ignored`(`tmp/`의 파일은 git이 무시합니다)와 `git log --branches --not --remotes`로 확인합니다.
