<!-- Translated from docs/manual/en/install.md, SHA-256 ed87856a3d4b814a3bd13ce3a62aaee4940ce6b92bd51620b951ccec7307230d -->

# 명령으로 needs-human 설치하기

`install.sh`와 `nhctl setup`으로 needs-human을 구성하는 방법입니다. 빈 계정에서 시작해 운영 봇이 실행되는 데까지 갑니다. 대부분은 에이전트가 하고, 바뀌는 것마다
동의를 받습니다. 로그인, 동의, 비밀 값이 필요한 몇 가지는 직접 해야 합니다.

같은 일을 손으로 하는 방법과 값마다의 이유는 [setup.md](setup.md)에 있습니다. 여기서 어떤 단계가 멈추거나, 직접 하고 싶은 단계가 있을 때 봅니다. 설치한 뒤에 필요한 일은
[operations.md](operations.md)에, 전체가 함께 동작하는 방식은 [how-it-works.md](how-it-works.md)에 있습니다.

- webhook URL, App 개인 키, 토큰은 문서, 이슈, 대화, 파일 어디에도 적지 않습니다. 여기 나오는 명령은 대화에서 이런 값을 묻지 않습니다.
- 명령의 `<...>`는 자리표시자입니다. 자기 값으로 바꿉니다.

## 필요한 것

- macOS와 Command Line Tools(`xcode-select --install`), Python 3.11 이상(예: Homebrew의 Python).
- 오너로 로그인한 `gh`와 scope `repo`, `project`: `gh auth login`, 이어서 `gh auth refresh -s project`. 둘 다 터미널과 브라우저에서 확인을 받으므로 터미널 창을 열어 직접 실행합니다. 지금 있는 scope는 `gh auth status`로 봅니다.
- 커밋에 쓸 이름과 이메일 주소를 설정한 `git`.
- 답을 자동으로 전달하려면 Orca. 없으면 [운영 봇 없이 쓰기](#운영-봇-없이-쓰기)를 봅니다.
- 첫 프로젝트의 에이전트가 일하는 폴더와 그 에이전트. Orca를 쓰면 그 에이전트의 터미널에 고정된 제목이 있어야 합니다.

시작하기 전에 정할 것입니다. 에이전트와 함께 하면 이야기하면서 정하고, 에이전트가 볼 수 있는 값은 먼저 제안합니다.

| 값 | 예 |
| --- | --- |
| 이슈 저장소의 이름. 비공개로 만듭니다 | `alice/inbox` |
| 도구 폴더와 인스턴스 폴더(이슈 저장소의 checkout). 둘 다 다른 저장소 바깥에 둡니다 | `~/work/needs-human`, `~/work/inbox` |
| 이슈에 쓰는 글의 언어. `en` 또는 `ko` | `ko` |
| 운영 봇의 시간대 | `Asia/Seoul` |
| Orca에서 운영 봇의 이름. 이미 있는 봇이어도 됩니다 | `Operator` |
| 에이전트가 전역 지침으로 읽는 파일. 이 사용자의 모든 프로젝트에서 Claude Code는 `~/.claude/CLAUDE.md`를, Codex는 `~/.codex/AGENTS.md`를 읽습니다. 둘이 파일 하나를 함께 쓰는 방법은 [setup.md의 7단계](setup.md#7-에이전트-규칙)에 있습니다 | `~/.claude/CLAUDE.md` |

## 에이전트와 함께 하기

도구를 아직 clone하지 않았으면 clone하고, 일반 세션이나 봇의 Home Chat에서 에이전트에게 맡깁니다([어느 세션에서 할지](#어느-세션에서-할지)). 에이전트는 이 문서를 따르는 스킬 `needs-human-setup`을 읽습니다.

```bash
gh repo clone cozyhous/needs-human <tool-dir> -- --branch release
```

```text
Help me install needs-human. The tool is in <tool-dir>. Read skills/needs-human-setup/SKILL.md there and follow it.
Begin with the talk: what it changes, what I have to decide, and what you recommend. Change nothing before I agree.
```

1. 에이전트가 GitHub, 이 Mac, Orca에 무엇이 만들어지는지와 직접 할 일을 설명합니다. 지금 무엇이 있는지 보기만 하고 아직 아무것도 바꾸지 않습니다.
2. 선택할 것을 함께 정합니다. 운영 봇을 쓸지, 새 봇을 만들지 있는 봇을 쓸지, 도구를 자동으로 갱신할지, 첫 프로젝트, 규칙을 넣을 파일, 언어입니다. 에이전트가 무엇이 달라지는지와 추천을 말하고, 나중에 바꾸기 어려운 것도 알려 줍니다.
3. 정한 것을 요약해 보여 줍니다. 동의하면 설치를 시작합니다.
4. 그 뒤에도 단계마다 무엇이 바뀌는지 보여 주고 따로 동의를 받습니다. 전역 지침에 넣을 절은 따로 논의합니다. 에이전트가 지침 파일을 읽고 절과 맞지 않는 규칙을 보여 주며, 그 규칙을 마음대로 고치지 않습니다.

직접 해야 하는 일이 나오면 에이전트가 어디를 눌러야 하는지 알려 줍니다. App의 키와 webhook URL은 에이전트에게 보여 주지 않습니다.

[필요한 것](#필요한-것) 가운데 빠진 것이 있으면, 예를 들어 scope `project`가 없으면 에이전트가 실행할 명령을 알려 줍니다. 터미널 창에서 그 명령을 실행하고, 끝났다고 말한 뒤 같은 세션에서 이어 갑니다. `nhctl setup status`는 `install.sh`를 실행한 뒤에야 쓸 수 있고,
여기서는 필요하지 않습니다. 그 세션이 이미 없으면 새 세션에서 위의 말을 다시 합니다. 요약에 동의하기 전까지는 에이전트가 아무것도 바꾸지 않습니다.

### 어느 세션에서 할지

needs-human을 설치할 이 Mac에서 연 세션이어야 합니다.

| 세션 | 할 수 있는 것 |
| --- | --- |
| 터미널이나 Orca 워크스페이스에서 연 코딩 에이전트의 일반 세션 | 전부. 가장 권하는 방법입니다 |
| Orca 봇의 Home Chat | 전부. 그 봇을 운영 봇으로 써도 됩니다 |
| 운영 봇의 다른 채팅 | [6단계](#6-운영-봇과-자동화)의 `webhook`과 `automations`를 뺀 전부. 이 두 단계는 위의 두 세션 중 하나에서 합니다 |

- **어느 세션에서든 직접 실행할 명령이 있습니다.** `gh auth login`, `gh auth refresh`, `nhctl setup app`, `nhctl setup import-key`는 채팅이 아니라 이 Mac에서 연 터미널 창에서 직접 실행합니다.
- **운영 봇의 다른 채팅에서 하지 않는 이유:** webhook 자동화는 실행할 때마다 새 채팅을 열어야 합니다. 그런데 Orca의 도움말(`orca automations create --help`)에 따르면 Home Chat이 아닌 채팅에서 만든 자동화는 새 채팅이 아니라 만든 채팅에서 실행될 수 있습니다. `nhctl setup`도 이 명령을 쓰므로, 두 단계는 그럴 일이 없는 세션에서 합니다.
  `nhctl setup`은 실행마다 새 채팅을 열도록 Orca에 요청합니다. 자동화를 만든 직후에는 어디에서 실행되고 결과가 어디로 가는지 확인하고, 하나라도 요청과 다르면 자동화를 끄고 단계를 멈춥니다. 그때는 위의 두 세션 중 하나에서 같은 단계를 다시 plan하고 apply합니다.
- **운영 봇의 Home Chat에서 할 때 다른 점:** 1시간 점검과 답을 기다리는 세션의 점검이 이 채팅에서 실행됩니다. 그래서 두 점검을 켠 뒤에는 설치하는 대화 사이에 점검 메시지가 섞일 수 있습니다. 또 이 채팅의 에이전트가 바로 운영 봇입니다. [마지막 확인](#7-마지막-확인)에서 오너가 단 답은 이 채팅이 아니라
  webhook으로 시작된 실행이 기록합니다.
- **새로 만들 운영 봇은 아직 없어도 됩니다.** 6단계에서 만듭니다. 그때까지는 일반 세션이나 이미 있는 봇의 Home Chat에서 합니다.
- **언제든 다른 세션에서 이어 갈 수 있습니다.** 1단계를 마친 뒤에는 어느 세션에서든 `nhctl setup status`가 끝난 단계와 다음 단계를 보여 줍니다. 남은 단계에 대해 정한 것은 대화에만 있으므로, 요약을 새 세션에 옮겨 줍니다.

## 명령의 동작

| 명령 | 하는 일 |
| --- | --- |
| `nhctl setup status [<단계>]` | 설치가 어디까지 됐는지 보여 줍니다. 아무것도 바꾸지 않고, 남은 것이 있으면 1로 끝납니다 |
| `nhctl setup plan <단계>` | 그 단계가 무엇을 바꾸는지 보여 줍니다. 대상마다 지금 값과 바뀔 값이 나옵니다. 아무것도 바꾸지 않고 이 계획의 ID를 출력합니다 |
| `nhctl setup apply <단계> --yes --plan <ID>` | 바로 이 계획을 실행합니다. 그 사이에 달라진 것이 있으면 멈춥니다. 그때는 다시 plan합니다 |
| `nhctl setup adopt <대상> --id <ID> --yes` | 이미 있는 것을, 확인한 뒤에 그대로 씁니다 |
| `nhctl setup confirm <대상> --yes` | 화면에서만 볼 수 있고 명령으로는 읽을 수 없는 것을 확인했다고 적어 둡니다 |

- `plan`에 준 옵션은 `apply`에도 똑같이 줍니다.
- 무언가를 바꾸는 명령은 macOS 사용자마다 한 번에 하나만 실행됩니다. 다른 인스턴스의 명령도 마찬가지입니다. 앞의 명령이 끝나지 않았으면 다음 명령은 `Another command of setup has not ended yet`라고 하며
  바로 멈춥니다. 브라우저를 기다리는 동안의 `nhctl setup app`도 여기에 들어갑니다. 이때 쓰는 빈 파일이 `~/.config/needs-human/setup.lock`입니다. 늘 남아 있는 파일이라, 있다고 해서 명령이 실행 중인
  것은 아닙니다. 이 사용자의 모든 인스턴스가 함께 쓰므로 시험이 끝난 뒤에도 지우지 않습니다.
- 상태는 `done`(끝남), `to do`(할 일이 있음), `for a person`(사람이 할 일), `waiting`(다음 1시간 점검처럼 먼저 일어나야 하는 일이 있음), `blocked`(다른 단계가 먼저이거나 고칠 것이 있음),
  `left out`(여기서는 필요 없음), `unknown`(네트워크가 끊긴 경우처럼 읽지 못함)입니다.
- **언제 멈춰도 됩니다.** 상태는 늘 GitHub, Orca, 파일에서 읽습니다. 그래서 `status`가 지금 위치를 알고, 같은 단계를 다시 실행하면 멈춘 데서 이어집니다.
- **이미 있는 것을 덮어쓰지 않습니다.** 이름이 같은 저장소, 보드, 자동화, 링크, Keychain 항목, 절이 있는데 setup이 만든 것이 아니면 그 단계는 멈춥니다. 무엇을 찾았는지, 어떻게 하면
  되는지 함께 나옵니다.
- 인스턴스 폴더의 파일을 바꾸면 단계마다 커밋 하나로 이슈 저장소에 push합니다. 커밋하지 않은 변경이 있으면 그 단계는 멈춥니다.
- 비밀이 아닌 값(App ID, 보드 번호 등)은 `config/instance.yaml`에 있습니다. 봇과 자동화의 ID, 그리고 확인한 내용은 상태 폴더의 `setup/record.json`에
  있습니다.

## 1. nhctl

셸이 이 이름을 이미 알고 있는지 먼저 봅니다.

```bash
command -v nhctl
```

아무것도 나오지 않거나, `install.sh`를 전에 실행했다면 `~/.local/bin/nhctl`의 전체 경로가 나와야 합니다. 다른 경로, alias, 함수가 나오면 여기서 멈춥니다. 아래의 명령이 모두 그것을 실행하게 됩니다.
이때 할 일은 [setup.md의 5단계](setup.md#5-nhctl-설치)에 있습니다. 아니면 다음을 실행합니다.

```bash
<tool-dir>/install.sh && ~/.local/bin/nhctl setup status
```

`install.sh`는 `<tool-dir>/.venv`에 Python 환경을 만들어 `cryptography`와 `PyYAML` 패키지를 내려받고, `~/.local/bin/nhctl` 링크를 만듭니다. `--dry-run`을 주면 무엇을 할지 말하기만 합니다. 같은 자리에 다른 것이
있으면 아무것도 바꾸지 않고 무엇인지 알려 주며, `status`도 실행되지 않습니다. 해결하기 전에는 다음으로 넘어가지 않습니다. `~/.local/bin`이 `PATH`에 없다고 나오면 셸 설정 파일에
더합니다. 그다음 새 터미널에서 `command -v nhctl`을 실행합니다. `~/.local/bin/nhctl`의 전체 경로가 나와야 합니다. 그때까지는 아래 명령의 `nhctl`을 `~/.local/bin/nhctl`로 씁니다.

`status`는 모든 단계를 보여 줍니다. 처음 두 단계 `install`과 `system`이 `done`이어야 합니다. 빠진 것마다 고치는 방법이 함께 나옵니다.

## 2. 파일, 저장소, 첫 프로젝트

여기부터는 `plan` 줄이 출력한 내용을 읽은 뒤, 같은 줄에서 `plan`을 `apply`로 바꾸고 끝에 `--yes --plan <ID>`를 붙여 실행합니다. 뒤의 단계도 모두 같습니다. 그러니 블록을 통째로 실행하지 않고 한 줄씩 실행합니다.

- `plan`은 바꿀 것이 있을 때만 ID를 출력합니다. ID가 없으면 `apply`할 것도 없습니다.
- `for a person`은 직접 할 차례라는 뜻입니다. 나온 대로 하고 결과를 눈으로 본 다음에 `confirm` 줄을 실행합니다. 이때 `apply`는 맡은 일을 다 하고도 1로 끝납니다. 오류가 아닙니다.
- `waiting`이면 나중에 다시 봅니다.

예를 들어 `nhctl setup plan board --title "My questions"` 다음에는 `nhctl setup apply board --title "My questions" --yes --plan <ID>`를 실행합니다. 공백이 있는 경로와 제목은 따옴표로 묶습니다.

```bash
nhctl setup plan settings --folder <instance-dir> --set owner=<owner> --set repository=<repo> \
  --set language=<en 또는 ko> --set timezone=<Area/City> --set operator.bot=<bot>
nhctl setup plan repository
nhctl setup plan project --key <key> --name "<프로젝트 이름>" --folder <에이전트가 일하는 폴더> \
  --orca-repo <orca repo list에 나오는 이름> --terminal-title <터미널 제목>
```

- `<repo>`는 `alice/inbox`처럼 소유자와 이름을 함께 적습니다. 설정과 Registry는 이 비공개 저장소에 커밋되며, 폴더의 경로와 터미널 제목도 들어갑니다.
- `settings`는 설정, Registry, 그리고 `~/.config/needs-human/instance`를 만듭니다. 마지막 파일은 이 사용자의 모든 nhctl이 쓸 인스턴스 폴더를 가리킵니다. 이슈에 한국어로 쓰려면 `language`를 `ko`로 합니다. 정할 수 있는 키는 모두
  [templates/instance/config/instance.yaml](../../../templates/instance/config/instance.yaml)에 있습니다.
- 운영 봇이 일지를 적을 Orca 항목이 있으면 `--set operator.log_item="<item>"`을 더합니다. 없으면 봇은 자기 대화에 일지를 남깁니다.
- 운영 봇의 1시간 점검은 도구를 자동으로 갱신합니다. 새 버전을 먼저 살펴보고 적용하려면 `--set update.automatic=false`를 더합니다([차이](operations.md#도구의-자동-갱신)).
- `repository`는 비공개 저장소와 첫 커밋을 만듭니다.
- `project`는 에이전트가 하나인 프로젝트를 더합니다. 에이전트 ID는 `<key>:claude:main`입니다. 뒤의 두 부분은 `--engine`과 `--role`로 바꿉니다. Codex라면 `--engine codex`를 더합니다. `<key>`는 직접 정하는 짧은 이름이고, 프로젝트의 GitHub 저장소는 없어도 됩니다.
  터미널마다 제목(`title`)과 폴더(`worktreePath`)는 `orca terminal list --json`에 나옵니다. 이 폴더에 이 제목의 터미널이 정확히 하나여야 답을 전달할 수 있습니다. 해당 프로젝트의 저장소에 있는 이슈에 관한 옵션은
  [operations.md의 "프로젝트 추가하기"](operations.md#프로젝트-추가하기)에 있습니다.

## 3. 라벨, 보드, 양식

```bash
nhctl setup plan labels
nhctl setup plan board
nhctl setup plan views
nhctl setup confirm views --yes
nhctl setup confirm workflows --yes
nhctl setup plan forms
```

이 가운데 둘은 보드 페이지를 눈으로 봐야 합니다. 주소는 `nhctl setup status views`와 `nhctl setup status workflows`에 나옵니다.

- **먼저 뷰 두 개의 정렬을 정합니다.** GitHub는 명령으로 Updated 정렬을 넣지 못하게 합니다. 그래서 All과 Decisions는 정렬 없이 만들어집니다. 뷰마다 주소가 `status views`에 나옵니다. 그 화면에서
  View → Sort by → Updated를 두 번(처음은 오름차순, 두 번째는 내림차순) → Save view → 확인 창 "Save display options for …?"의 Save 순서로 누릅니다. 마지막 Save를 누르지 않으면 저장되지 않고, `status`에도
  할 일로 계속 나옵니다.
- **`confirm views` 전에:** 탭 일곱 개가 `status`에 나온 순서대로 있고 Needs me가 맨 앞인지, 표마다 제목 뒤에 필드 다섯 개가 보이는지 봅니다(Decisions에는 정렬 때문에 Updated도 보일 수 있습니다). 아니면 끌어서 옮깁니다. 탭의 순서는 GitHub가 명령에
  알려 주지 않습니다.
- **`confirm workflows` 전에:** Auto-add to project와 Auto-archive items를 뺀 자동화가 모두 꺼져 있어야 합니다. 이 둘은 켜도 되고 꺼 두어도 됩니다. GitHub는 새 보드에 자동화 몇 개를 켜 두는데, 어떤 것인지는 바뀔 수 있습니다. GitHub가 켜져 있다고
  알려 주는 것은 `status workflows`에 모두 나옵니다. 그 목록에 빠진 것이 있을 수 있으니 페이지에서도 끝까지 봅니다. 켜 두면 카드를 보드에 올리거나 옮기고, 보드 동기화는 그것을 오너가 한 일로 봅니다. 쓸모 있는 두 자동화를 설정하는 방법은
  [setup.md의 "기본 자동화"](setup.md#기본-자동화)에 있습니다.

## 4. GitHub App

이 부분은 자기 터미널에서 직접 합니다. 에이전트가 실행하면 안 되고, 터미널이 아니면 명령이 실행을 거절합니다.

```bash
nhctl setup app
```

브라우저가 열립니다. 오너로 로그인해 버튼을 누르고, 이어서 Create GitHub App을 누릅니다. App은 이슈를 읽고 쓰는 권한을 받습니다. 여기에 GitHub가 저장소 메타데이터를 읽는 권한을 더하고, 다른 권한은 없습니다. 개인 키는 곧바로 Keychain에 들어갑니다. 화면에 나오지 않고 파일로도 남지
않습니다. 그다음은 에이전트를 통해서 해도 됩니다.

```bash
nhctl setup plan app
nhctl setup confirm app-private --yes
```

- **`confirm app-private` 전에:** `status`가 알려 주는 페이지의 Advanced에 "Make public" 버튼이 있는지 봅니다. 있으면 App이 비공개이고, 다른 사람은 설치할 수 없습니다.
- 브라우저가 명령으로 돌아오지 않았거나 Keychain이 키를 거절했으면, App은 이미 만들어졌을 수 있습니다. 하나 더 만들지 않습니다. 어디를 볼지는 `nhctl setup status app`이 알려 줍니다. App을 열어
  Generate a private key를 누르고, 내려받은 파일을 `import-key`에 줍니다. 그다음 그 파일을 지우고, App 페이지에서 잃어버린 키도 지웁니다.
- App은 needs-human 전용으로 만듭니다. 다른 일에 쓰고 있는 App은 쓰지 않습니다. 권한, 저장소, webhook을 바꿔야 해서 그쪽이 멈춥니다.
- 브라우저에서 App을 직접 만들고 싶으면 `nhctl setup app --manual`을 실행합니다. 값이 채워진 주소를 출력합니다. 키는 `import-key`로 넣습니다.

  ```bash
  nhctl setup import-key <내려받은 파일>.pem --app-id <App ID>
  ```

이제 App을 설치합니다. 주소는 `nhctl setup status installation`에 나옵니다. Install, 자기 계정, **Only select repositories**, 이슈 저장소, Install 순서로 누릅니다. 그다음:

```bash
nhctl setup plan installation
```

설치를 찾아 그 ID를 설정에 적고, 에이전트마다 그 폴더에서 `nhctl whoami`를, 이어서 `nhctl issue list`를 실행해 봅니다. GitHub가 404로 답하거나 저장소가 빠져 있으면 먼저 설치 페이지의 Repository access를 봅니다. 바꾼 선택은 **Save**를 눌러야
적용됩니다.

이 단계는 App이 이슈 저장소 하나만 쓸 수 있을 때 통과합니다. 다른 저장소의 이름이 나오고 그쪽에서 이 App을 쓰고 있으면, 그 저장소를 App에서 빼지 않습니다.

**이슈 저장소에 이미 이슈가 있으면** 다른 App으로 바꾸지도 않습니다. nhctl은 설정에 있는 App이 쓴 결정과 이슈만 인정하고, 그 기록을 다른 App으로 옮기는 명령은 없습니다. nhctl이 지금 App으로 동작하는 동안은 그대로 쓰고, 이 단계는
끝나지 않은 상태로 둡니다. 아래 방법은 App이 그 저장소에 이슈도 댓글도 쓴 적이 없을 때만 씁니다.

**새로 설치하는 중이면** 이 설치에만 쓸 App을 따로 만듭니다. 지금 App과 그 키는 그대로 둡니다.

1. Keychain 항목의 이름을 새로 정합니다: `nhctl setup plan settings --set github_app.keychain.service=<새 이름>`, 이어서 그 `apply`.
2. 자기 터미널에서 `nhctl setup app --again --name <새 App 이름>`을 실행합니다. 직접 만들려면 `--manual`을 더합니다.
3. 위와 같이 `nhctl setup plan app`부터 이어서 하고, 새 App을 이슈 저장소에만 설치합니다.

여기까지 하면 이슈를 등록하고, 읽고, 결정을 기록할 수 있습니다.

## 5. 감시, 스킬, 지침

```bash
nhctl setup plan watches
nhctl setup plan skills
nhctl setup plan settings --set paths.rules_files=<전역 지침 파일>
nhctl setup plan rules
```

- `watches`는 운영 봇의 1시간 점검이 결정, 늦은 댓글, 작업 요청을 언제부터 볼지 정합니다. GitHub에서 저장소를 구독하는 Watch와는 관계가 없습니다. 새 저장소에서는 잃을 것이 없습니다. 전에 쓰던 저장소라면 처리한 것으로 치게 될 결정, 늦은 댓글, 작업 요청을 모두 보여 줍니다(최근 이슈 1,000개와 작업 요청 200개까지). 이 목록을 하나씩
  확인합니다. 더 볼 것이 하나도 없을 때만 `--restart-from-now`를 붙여 다시 plan합니다.
- `skills`는 Claude Code와 Codex에 스킬을 링크합니다. 같은 이름의 링크가 다른 곳을 가리키고 있으면 그대로 두고, 어디를 가리키는지 알려 줍니다.
- `rules`는 에이전트의 전역 지침에 절 하나를 두 표시 줄 사이에 넣습니다. 그 바깥은 그대로 둡니다. 나중에 설정을 바꾸면 차이가 보이고, `plan rules`로 절을 다시 맞춥니다. 에이전트는
  다음 세션을 시작할 때 이 절을 읽습니다. 프로젝트 폴더에서 세션을 새로 열어 needs-human 절을 읽었는지 물어봅니다. 파일이 여럿이면 `:`로 나눕니다.
- **절을 다시 빼려면** `<!-- needs-human rules: <repo> -->` 줄부터 `<!-- end of needs-human rules: <repo> -->` 줄까지 지웁니다. `rules`는 파일을 바꾸기 전마다 상태 폴더의 `setup/backup`에 사본을 둡니다. 기본 위치는 `~/.local/state/needs-human/setup/backup`입니다.
  사본의 이름은 시각으로 시작합니다. 사본을 되돌려 놓으면 그 뒤에 파일에서 고친 다른 내용도 함께 사라집니다. 두 표시 줄 사이에 직접 쓴 내용은 다음 `apply` 때 바뀌므로 자기 규칙은 그 바깥에 둡니다.
- **`rules`에 동의하기 전에:** 이 절은 PR을 만든 에이전트에게 ready 전환과 머지도 맡깁니다. 바로 그 머지를 이슈에서 승인했고 checks가 통과했을 때만입니다. 그 과정에서 에이전트가 최신 main을 반영하고 충돌을 풀 수 있습니다.
  앞으로도 직접 머지하려면 같은 파일의 표시 바깥에 "PR의 ready 전환과 머지는 모두 오너가 한다. needs-human 절의 내용과 상관없이 에이전트는 둘 다 하지 않는다."처럼 직접 한 줄을 적습니다.
- `plan rules`는 더하거나 빼는 줄을 모두 보여 줍니다. 새 파일이면 들어갈 내용 전체가 나옵니다.
- 운영 봇을 쓰면 `rules`가 끝나야 마지막 확인을 시작할 수 있습니다. 모든 프로젝트가 읽는 파일에 절을 넣고 싶지 않으면 그 프로젝트의 세션만 읽고 저장소에는 들어가지 않는 파일을 적습니다. Claude Code라면 프로젝트 폴더의 `CLAUDE.local.md`이고, Git이 무시하게 해 둡니다(그러면 `git check-ignore CLAUDE.local.md`가 파일 이름을 출력합니다). 이 파일에 절과 어긋나는 규칙이 이미 있는지 먼저 봅니다. 다른 worktree에는 파일을 따로 만들어야 합니다. 프로젝트에 `CLAUDE.md`가 없으면 Claude Code는 기본 설정에서 그 폴더의 `AGENTS.md`를 더 읽지 않습니다.
- **프로젝트의 `CLAUDE.md`나 `AGENTS.md`는** 그 저장소를 읽을 수 있는 사람 모두에게 공개되고, worktree에는 커밋한 뒤에야 들어갑니다. 이 절에는 등록된 모든 프로젝트와 그 폴더, 이슈 저장소, 도구 폴더가 나옵니다. 커밋하기 전에 전체 내용을 읽어 보고, 프로젝트를 추가할 때도 다시 확인합니다.

## 6. 운영 봇과 자동화

설정에 적은 이름으로 이 Mac의 Orca 앱에서 봇을 만듭니다. 이미 있는 봇을 쓰면 만들지 않아도 됩니다. `orca automations trigger-options --bot <bot>`의 출력에 `webhook.call`이 있어야 하고, 봇이 `nhctl`, `gh`, `orca`를 실행할 수 있어야 합니다. 그다음:

```bash
nhctl setup plan bot
nhctl setup plan webhook
nhctl setup confirm webhook --yes
nhctl setup plan automations
```

- 자동화는 모두 **꺼진 상태로** 만듭니다. 마지막 단계에서 켭니다. 켠 뒤에 webhook 자동화는 오너가 댓글을 달거나 이슈를 바꿀 때마다 실행됩니다. 1시간 점검은 매시 정각에 실행됩니다. 도구 폴더를 `release` 브랜치로(`update.automatic`이 false이면 제외), 인스턴스 폴더를 `main`으로 갱신하고(스킬도 함께 새 버전이
  됩니다), 보드를 맞추고, 놓친 것이 있는지 찾습니다. webhook 자동화는 실행마다 채팅을 새로 열고, 끝난 지 1시간이 넘은 지난 실행의 채팅을 닫습니다. 기록은 Orca에 남습니다.
- **`confirm webhook` 전에:** Orca에서 `status webhook`이 알려 주는 이름, 봇, ID의 자동화를 열어 **Copy URL**을 누르고, 그 주소를 App 페이지(General, Webhook URL)에 붙여 넣습니다. Active를 켜고 Save changes를 누릅니다. 이어서 Permissions & events의
  Subscribe to events에서 Issues와 Issue comment를 고르고 Save changes를 누릅니다. 이 주소는 비밀입니다. 아는 사람은 누구나 실행을 시작할 수 있습니다. 다른 곳에는, 에이전트와의 대화에도 붙여 넣지
  않습니다.
- 선택: `nhctl setup plan automations --with agent-wait`을 쓰면 답을 기다리는 세션을 10분마다 찾아 그 질문을 이슈로 등록하게 하는 자동화도 만듭니다. 등록하지 않은 것까지 Orca에 있는 그 프로젝트의 워크스페이스를 모두 봅니다. 찾아낸 세션의 마지막
  메시지를 상태 폴더에 저장하고, 봇이 그 세션을 더 읽을 수도 있습니다([watches.md](watches.md#답을-기다리는-세션선택)).
- 나머지 선택 자동화(프로젝트 이슈의 변화, 새 이슈, 업스트림의 수정)는 [watches.md](watches.md)대로 손으로 만듭니다. Orca의 GitHub 연결은 그중 일부에만
  필요합니다.

## 7. 마지막 확인

결정 하나를 처음부터 끝까지 보냅니다. 에이전트가 질문을 등록하고, 오너가 답하고, 운영 봇이 답을 기록해 에이전트에게 전달합니다. 이것이 되어야 나머지 자동화를 켭니다. 프로젝트 에이전트의 세션이 실행 중이어야
합니다. 이 질문은 setup이 직접 등록합니다. 그래서 에이전트가 규칙을 읽었는지는 여기서 알 수 없습니다. 5단계처럼 새 세션에 물어봅니다.

```bash
nhctl setup plan trial
```

`status`가 `done`이라고 할 때까지, 한 부분이 끝날 때마다 `plan`과 `apply`를 다시 실행합니다. 그 사이에는 `status`가 무엇을 기다리는지 알려 줍니다.

1. webhook 자동화만 켭니다.
2. `ping`을 다시 보냅니다. App 페이지의 Advanced, Recent Deliveries에서 Redeliver를 누릅니다. GitHub는 `ping`을 3일 동안만 보여 줍니다. 목록에 없으면 `--no-ping`을 붙여 진행합니다.
3. 에이전트의 이름으로 작은 질문 이슈가 등록되고, 오너가 멘션됩니다.
4. 오너가 평소 말투로 댓글을 답니다. 이슈는 닫지 않습니다.
5. 운영 봇이 답을 기록합니다. 에이전트의 세션을 봅니다. 이 이슈와 이 답이 적힌 메시지가 있어야 합니다. Orca에서 메시지를 보낸 실행을 찾아 둘을 함께 확인합니다.

   ```bash
   nhctl setup confirm delivery --run <실행 ID> --yes
   ```

6. 나머지 자동화를 켭니다. 이제 자동화가 저마다 예약된 시각에 한 번씩 실행되기를 기다립니다. 1시간 점검은 다음 정각에 실행되므로 한 시간 가까이 걸릴 수 있습니다. 직접 실행한 결과는 인정되지 않습니다. 모든 자동화가 예약된 시각에 점검을 마치면 `plan`과 `apply`를 마지막으로 한 번 더 실행합니다. 그러면 시험을 통과했다고 기록됩니다.

어느 부분이 실패해 더 진행하지 않으려면 시험을 취소합니다. `plan`만으로는 아무것도 꺼지지 않으므로, 이어서 나오는 `apply` 줄까지 실행합니다.

```bash
nhctl setup plan trial --cancel
nhctl setup apply trial --cancel --yes --plan <ID>
```

시험이 켠 자동화가 꺼집니다. 시험 전부터 켜져 있었거나 그 뒤에 누가 바꾼 자동화는 그대로 두고 이름을 알려 줍니다. 그것은 Orca에서 직접 봅니다. 자동화를 켜는 순간에 시험이 끊겼으면, 누가 켰는지 알 수
없다고 `plan`에 나옵니다. 이때는 `apply` 전에 오너가 그 자동화를 끌지 정합니다. `apply`는 `plan`에 바꿀 것으로 나온 자동화만 끕니다. 시험용 이슈를 닫을지는 직접 정합니다.

나중에는 운영 봇이 있으면 `nhctl setup health`가 마지막 1시간 점검이 모두 읽었는지 알려 줍니다. 읽지 못한 것이 있으면 이름을 대고 1로 끝납니다. 폴더 갱신, 보드, 1시간 점검의 감시 세 가지, 답을 기다리는 세션의 점검을 봅니다. 손으로 만든
선택 감시는 보지 않습니다. 그 오류가 어디에 남는지는 [watches.md](watches.md)에 있습니다.

## 운영 봇 없이 쓰기

Orca가 없어도 등록하고 읽고 기록할 수 있습니다. 자동으로 전달되는 것은 없습니다. 2단계에서 다음 블록을 씁니다. Codex라면 마지막 줄에 `--engine codex`를 더합니다.

```bash
nhctl setup plan settings --folder <instance-dir> --set owner=<owner> --set repository=<repo> \
  --set language=<en 또는 ko> --set timezone=<Area/City> --unset operator.bot
nhctl setup plan repository
nhctl setup plan project --key <key> --name "<프로젝트 이름>" --folder <에이전트가 일하는 폴더>
```

그러면 `watches`, `bot`, `connectors`, `webhook`, `automations`, `trial` 단계는 `left out`이 되고, 전역 지침의 절에는 봇이 할 일을 오너가 직접 한다고 적힙니다. 무엇을 해야 하는지는
[setup.md의 "Orca 없이 쓰기"](setup.md#orca-없이-쓰기)에 있습니다. `nhctl setup status`에 `done`과 `left out`만 나오면 설치가 끝난 것입니다. 지침에 절을 넣지 않으려면 5단계의 마지막 두 줄 대신 `nhctl setup plan settings --set rules_left_out=true`를 실행합니다. 그러면 `rules`도 `left out`이 되고, 세션마다 프로젝트 에이전트에게 needs-human을 써도 되고 운영 봇은 없다고 말해 줘야 합니다. `needs-human-agent` 스킬에는 머지 Approval이 승인되면 에이전트가 머지한다는 규칙이 있습니다. 머지를 모두 직접 하려면 그것도 말해 주거나 지침에 한 줄 적어 둡니다.
흔히 쓰는 지침 파일이나 setup이 아는 파일에 절이 아직 있으면 `status rules`가 그 파일과 할 일을 알려 줍니다. 그 파일이 `@`로 불러오는 파일이나 `CLAUDE_CONFIG_DIR`처럼 따로 정한 지침 폴더는 보지 않으므로 직접 확인합니다. `--unset rules_left_out`을 쓰면 이 단계를 다시 할 수 있습니다.

마지막 확인은 없습니다. `nhctl setup health`도 볼 점검이 없다고 알려 주고 0으로 끝납니다. 대신 질문 하나를 처음부터 끝까지 보내 봅니다. 프로젝트의 새 세션에서 `nhctl whoami`가 에이전트의 ID를 출력하는지 봅니다. 그 에이전트에게 프로젝트의 작은 선택 하나를 Decision으로 등록하고 판단을 요청하게 합니다. 예를 들면 날짜를 숫자로 보여 줄지 월 이름으로 보여 줄지입니다. 파일은 고치지 말라고 합니다. 보드의 Needs me 뷰에 질문이 보입니다. 댓글로 답하고, 그 세션에 댓글을 읽고 결정으로 기록해 달라고 합니다. 그다음 `nhctl decision show <이슈 저장소 이름>#<번호>`(예: `inbox#1`)를 실행하면 닫힌 이슈와 지금 유효한 답이 나옵니다.

나중에 봇을 더하려면 프로젝트에 아직 없는 값을 먼저 채워 커밋하고 push합니다. `registry/projects.yaml`에는 프로젝트의 `orca.repo`와 `orca.root`를, `registry/agents.yaml`에는 에이전트의 `orca.terminal_title`을 적습니다. 그다음 `operator.bot`을 정하면 `status`가 남은 단계를 알려 줍니다. 봇이 있으면 양식의 설명이 달라지므로 `forms`도 다시 해야 합니다. 절을 넣지 않기로 했었다면 같은 명령에 `--unset rules_left_out`을 더합니다. 봇이 있으면 절이 꼭 필요합니다.
전에 봇을 쓰던 설치라면 App의 webhook을 다시 켜고 Issues와 Issue comment 이벤트를 고릅니다. `status`는 전에 쓰던 자동화를 기억하므로, 자동화가 꺼져 있어도 봇에 관한 단계를 `done`으로 보여 줄 수 있습니다. 그래서 `nhctl setup plan trial --new`로 최종 점검을 반드시 다시 합니다. 점검이 끝나면 1시간 점검이 켜지고, 기다리는 세션 점검이 있으면 그것도 켜집니다. 손으로 만든 자동화는 꺼진 채로 남습니다. 계속 쓸 것을 Orca에서 직접 켜고 `orca automations list`로 켜졌는지 확인합니다.

## 단계가 멈출 때

| 나오는 말 | 할 일 |
| --- | --- |
| setup이 만들지 않은 것이 이미 있다 | 무엇인지 봅니다. 손으로 설치할 때 만든 것처럼 맞는 것이면, 나온 ID로 `nhctl setup adopt <대상> --id <ID> --yes`를 실행합니다. 아니면 설정에서 다른 이름을 고릅니다 |
| setup이 만들기 시작한 것을 찾을 수 없다 | 요청이 아직 처리되는 중일 수 있습니다. 몇 분 뒤에 알려 준 곳을 봅니다. 확실히 없을 때만 `status`가 알려 준 명령을 실행합니다. `--not-made <표시> --yes`로 끝나고, 그때 만들려던 것 하나만 잊습니다 |
| 그 ID의 자동화가 Orca에 더는 없다 | 일부러 지웠으면 `status`가 알려 준 명령을 실행합니다. `--not-made <ID> --yes`로 끝나고 그 ID만 잊습니다. 이어서 새로 만드는 명령도 알려 줍니다(기다리는 세션 점검은 `nhctl setup plan automations --with agent-wait`). 다른 자동화를 쓰려면 `adopt`로 넘겨받습니다. webhook 자동화를 새로 만들면 주소도 새로 생깁니다 |
| 아직 시험하지 않은 자동화가 있다 | 최종 점검을 통과한 뒤에 만들었거나 넘겨받은 것입니다. 꺼져 있거나, 켜져 있어도 제대로 동작하는지 확인한 적이 없습니다. 먼저 할 일은 `nhctl setup status trial`이 알려 줍니다. 끝나지 않은 단계가 있거나, Orca에서 꺼야 할 다른 예약 자동화가 있을 수 있습니다. 그다음 `nhctl setup plan trial --new`로 점검을 다시 시작합니다. 마지막에 모두 다시 켜집니다 |
| 최종 점검을 시작할 때와 자동화나 봇이 다르다 | 최종 점검은 시작할 때 있던 것만 시험합니다. 취소하고(`nhctl setup plan trial --cancel`, 이어서 나오는 `apply`) 새로 시작합니다. 최종 점검이 끝나기 전에는 `adopt`로 봇이나 자동화를 넘겨받을 수 없습니다 |
| 이 명령이 시작해 둔 변경과 다른 것을 요청한다 | 시작한 변경을 먼저 끝냅니다. 옵션 없이 그 단계를 plan하면 변경 전체가 나옵니다. 필요 없으면 `--drop-change --yes`로 잊습니다 |
| 변경이 아직 GitHub에 없고 브랜치는 더 나아갔다 | git으로 인스턴스 폴더와 GitHub를 맞춥니다. 그다음 그 단계를 다시 plan합니다. 그 변경이 더는 필요 없으면 `--drop-change --yes`를 붙여 `apply`합니다. 기록만 지우고 파일은 그대로 둡니다 |
| 커밋하지 않은 변경이 있는 파일이 있다 | 커밋하거나 되돌린 뒤 다시 plan합니다 |
| Keychain 항목에 다른 키가 있다 | 누구의 키인지 알 수 없어 그대로 둡니다. 다른 이름을 고릅니다: `nhctl setup plan settings --set github_app.keychain.service=<이름>` |
| 전에 있던 감시의 비교 기준이 없거나 망가졌다 | 백업이 있으면 상태 폴더를 되돌립니다. 없으면 거기서 기다리던 것은 잃습니다. 백업이 없으면 `plan watches`의 목록을 확인합니다 |

그 밖의 문제는 [operations.md의 "문제 해결"](operations.md#문제-해결)에 있습니다.

## 나중에 바꾸기

- **프로젝트 추가:** `nhctl setup plan project --key <key> ...`. 라벨과 보드의 옵션도 함께 더합니다. 그다음 `forms`와 `rules`를 plan합니다.
- **설정 변경:** `nhctl setup plan settings --set <key>=<value>`. 그다음 `nhctl setup status`를 실행하면 결과가 설정과 맞지 않게 된 단계를 모두 알려 줍니다.
- **운영 봇을 그만 쓸 때:** 끝나지 않은 최종 점검이 있으면 취소합니다. `nhctl setup status webhook`과 `nhctl setup status automations`에 나오는 자동화를 Orca에서 끕니다. 손으로 만든 자동화([watches.md](watches.md))는 `orca automations list`에만 나오므로 함께 찾아 끕니다. 나중에 봇을 다시 쓸 때를 위해 무엇을 껐는지 적어 둡니다. App 페이지에서 webhook도 끕니다.
  그다음 `nhctl setup plan settings --unset operator.bot`을 실행하고 `forms`와 `rules`를 다시 plan합니다. 그 뒤로 직접 할 일은 [setup.md의 "Orca 없이 쓰기"](setup.md#orca-없이-쓰기)에 있습니다.
- **도구를 갱신한 뒤:** 프롬프트, 양식, 절이 달라졌는지 `nhctl setup status`로 봅니다.
- **App의 새 키:** 옛 키를 잃었거나 다른 사람이 알게 됐을 수 있을 때 만듭니다. Keychain에 옛 키가 아직 있으면 먼저 항목의 새 이름을 정합니다:
  `nhctl setup plan settings --set github_app.keychain.service=<이름>`. App 페이지에서 키를 만들고, `nhctl setup import-key <파일>.pem`을 실행하고, 내려받은 파일과 그 페이지의 옛 키를 지웁니다.
