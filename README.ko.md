<!-- Translated from README.md, SHA-256 dc07ef582f98066e41f2762df9ed80def9a798138b5860311077d0fdfe1ac2bd -->

![AI 코딩 에이전트가 터미널에서 A-1 명세의 stale-epoch 경우를 어떻게 처리할지 묻는 화면. 선택지 네 개를 보여 주지만 어느 것도 설명하지 않는다.](docs/images/banner.png)

# needs-human

코딩 에이전트가 사람에게 결정을 묻는 곳입니다. 모든 프로젝트의 질문, 승인, 작업 요청을 비공개 GitHub 저장소 하나에 모읍니다.

[English](README.md)

## 만들게 된 배경

Codex나 Claude 같은 코딩 에이전트에게 일을 맡기면 중간중간 사람에게 판단을 묻습니다. 그런데 설명도 질문도 아주 짧고, 에이전트만 아는 맥락을 전제로 할 때가 많습니다. 위 그림의 질문이 바로 그런 예입니다. 무엇을 정해 달라는 것인지 이해하려면 세션을 거슬러 읽어야 합니다. 여러 세션이 함께 물으면 어떤 질문이 남았는지, 무엇을 왜 그렇게 정했는지 추적하기도 어렵습니다. 그래서 이 도구를 만들었습니다.

에이전트는 사람의 결정이 필요한 질문을 배경과 선택지, 추천안과 근거까지 적어 GitHub 이슈로 올립니다. 사람은 한곳에서 읽고 답하고, 답은 기록으로 남아 운영 봇이 질문한 에이전트에게 전달합니다.

## 하는 일

- **열린 질문을 한곳에서 봅니다.** 질문마다 배경, 선택지, 추천안을 적은 이슈가 하나씩 있습니다. GitHub Projects 보드에서 모든 프로젝트의 질문을 함께 보고, 무엇이 답을 기다리는지, 얼마나 급한지, 무엇을 막고 있는지 알 수 있습니다.
- **답이 기록으로 남습니다.** 댓글로 답해도 되고 에이전트의 세션에서 답해도 됩니다. 어느 쪽이든 답한 사람의 말이 시각, 이어서 할 일과 함께 이슈에 그대로 남습니다. 마음이 바뀌면 가장 늦은 답을 따릅니다.
- **결정은 사람이 합니다.** 에이전트는 GitHub App을 쓰는 명령줄 도구 `nhctl`로 이슈를 올리고 고칩니다. 사람의 답이 없으면 `nhctl`은 결정을 확정하지 않습니다.
- **물어본 세션에 답을 전합니다.** [Orca](https://orca.dev)의 운영 봇이 답을 알아채고, 기록하고, 물어본 에이전트의 세션에 전달합니다. 놓친 것이 있는지는 매시간 점검합니다.
- **일을 맡길 수도 있습니다.** 이슈로 작업을 요청하면 운영 봇이 알맞은 에이전트에게 보냅니다. 진행 상황과 결과는 같은 이슈에 남습니다.
- **영어와 한국어를 지원합니다.** `nhctl`이 이슈에 쓰는 글과 이슈 양식은 영어와 한국어로 제공합니다. 도구의 출력은 영어입니다.

## 저장소에 들어 있는 것

| 부분 | 설명 |
| --- | --- |
| `nhctl` (`bin/`, `nhctl/`) | 에이전트와 운영 봇이 쓰는 명령줄 도구 |
| [needs-human-agent](skills/needs-human-agent/SKILL.md) | 프로젝트 에이전트의 스킬: 무엇을 묻고, 어떻게 등록하고, 답을 어떻게 기록하는지 |
| [needs-human-operator](skills/needs-human-operator/SKILL.md) | 운영 봇의 스킬. 감시 스크립트와 자동화 프롬프트가 들어 있습니다 |
| [needs-human-setup](skills/needs-human-setup/SKILL.md) | 설치 스킬. 에이전트가 사용자와 함께 전체를 구성할 때 씁니다 |
| [templates/instance/](templates/instance/) | 설정, 프로젝트와 에이전트 목록(Registry), 이슈 양식의 예시 |

저장소나 프로젝트 이름처럼 사용자마다 다른 값은 여기에 넣지 않습니다. 그런 값은 비공개 이슈 저장소의 checkout인 **인스턴스 폴더**에 둡니다. 이 저장소의 checkout은 **도구 폴더**라고 부르고, 누가 쓰든 내용이 같습니다.

## 필요한 것

- macOS만 지원합니다. GitHub App의 개인 키를 macOS Keychain에 두기 때문에 Linux에서는 동작하지 않습니다. Mac에서 실행하는 Docker 같은 Linux 컨테이너에서도 동작하지 않습니다.
- Python 3.11 이상. `nhctl`에 필요한 패키지 두 개는 `install.sh`가 설치합니다.
- [GitHub CLI](https://cli.github.com). 자기 계정으로 로그인하고 `repo`와 `project` 권한이 있어야 합니다.
- 이슈를 둘 비공개 저장소, Projects 보드, 직접 만든 GitHub App. 셋 다 설치하면서 만듭니다.
- 답을 자동으로 전달하려면 Orca. Orca가 없어도 `nhctl`로 등록하고 읽고 기록할 수 있습니다. 이때 [건너뛸 것과 직접 할 일](docs/manual/ko/setup.md#orca-없이-쓰기)은 설치 설명서에 있습니다.

## 설치

먼저 도구를 받습니다. `<tool-dir>`은 다른 저장소 안에 있지 않은 새 폴더의 절대 경로입니다.

```bash
gh repo clone cozyhous/needs-human <tool-dir> -- --branch release
```

그다음 코딩 에이전트에게 이렇게 말합니다.

```text
Set up needs-human for me. The tool is in <tool-dir>. Read skills/needs-human-setup/SKILL.md there and follow it.
```

에이전트가 몇 가지를 묻고, 단계마다 무엇이 바뀌는지 보여 준 뒤, 동의하면 진행합니다. 저장소, 라벨, 보드, 이슈 양식, 스킬, 자동화가 이렇게 만들어집니다. GitHub App 만들기처럼 직접 해야 하는 일도 몇 가지 있습니다. App의 키는 에이전트에게 보이지 않습니다. 마지막에는 질문 하나를 처음부터 끝까지 보내 시험합니다.

직접 설치할 수도 있습니다.

- **명령으로.** `<tool-dir>/install.sh`를 실행하고, 이어서 `~/.local/bin/nhctl setup status`를 실행합니다. 다음 단계를 알려 줍니다. 전체 순서는 [설치 설명서](docs/manual/ko/install.md)에 있습니다.
- **손으로.** [구성 설명서](docs/manual/ko/setup.md)에 단계마다 이유와 확인 방법이 있습니다.

`install.sh`는 도구 폴더 안에 Python 패키지 두 개를 설치하고 `~/.local/bin/nhctl` 링크를 만듭니다. 이미 있는 `nhctl`은 바꾸지 않습니다. [이름이 같은 다른 프로그램](docs/manual/ko/setup.md#5-nhctl-설치)이 있기 때문입니다.

## 간단한 예

프로젝트 `app`의 에이전트에게 결정이 필요합니다. 먼저 비어 있는 본문 뼈대를 만듭니다.

```bash
nhctl issue template --type decision > body.md
```

에이전트가 `body.md`에 배경, 선택지, 추천안을 적고 질문을 등록합니다.

```bash
nhctl issue create --type decision --project app --priority P1 --blocking \
  --title "repository 계층을 둘까요?" --body-file body.md
```

`issue create`는 새 이슈의 번호를 출력합니다. 여기서는 `#42`입니다. 에이전트가 이 번호로 판단을 요청합니다.

```bash
nhctl decision request 42 --body "운영 비용이 적은 B안을 추천합니다."
```

이 명령은 상태를 Needs Human으로 바꾸고 답할 사람을 멘션합니다. 이제 보드의 Needs me 뷰에도 이 질문이 보입니다.

[![Needs Human이라는 GitHub Projects 보드에서 Needs me 뷰를 연 화면. 사람의 답을 기다리는 결정 세 건과 승인 한 건이 우선순위, 유형, 프로젝트, 상태와 함께 표로 보인다.](docs/images/board-example.png)](docs/images/board-example.png)

*Needs me 뷰의 예입니다. 사람의 답을 기다리는 결정과 승인이 보입니다. 프로젝트와 이슈는 지어낸 것입니다. 누르면 원래 크기로 볼 수 있습니다.*

이슈 `inbox#42`를 읽고 댓글로 답하거나, 에이전트의 세션에서 바로 말합니다. 답은 말한 그대로 기록되고 이슈는 Decided로 닫힙니다.

```bash
nhctl decision relay 42 --quote "B로 가자. 운영 비용이 더 중요해." \
  --source "app-main 터미널" --at "2030-01-15 22:10 +01:00" \
  --decision "B안" --action "B안으로 구현한다"
```

GitHub에서 답했으면 운영 봇이 댓글 ID로 답을 기록하고 에이전트에게 전달합니다. 에이전트는 행동하기 전에 `nhctl decision show 42`로 기록을 확인합니다.

## 답을 전달하지 못할 때

- 운영 봇은 답을 전달하는 시점에 에이전트의 세션을 찾습니다. 맞는 세션이 없거나 둘 이상이면 추측해서 보내지 않습니다. 답을 보류하고, 이유를 이슈에 적고, 답한 사람에게 알립니다.
- Orca가 없으면 답이 자동으로 전달되지 않습니다. 에이전트에게 답했다고 말해 줍니다. 에이전트가 이슈의 댓글을 읽고, Decision이나 Approval이면 `nhctl decision relay`로 기록합니다. needs-human 자체에 관한 이슈의 답은 직접 기록합니다([Orca 없이 쓰기](docs/manual/ko/setup.md#orca-없이-쓰기)).
- webhook은 유실될 수 있습니다. 매시간 실행하는 점검은 답할 사람이 마지막 댓글을 단 열린 이슈를 찾습니다. 댓글에 계속 반응이 없으면 [이벤트를 다시 보냅니다](docs/manual/ko/setup.md#13-문제-해결).

## 문서

- [설치](docs/manual/ko/install.md): 빈 계정에서 시작해 운영 봇을 실행하기까지. `install.sh`와 `nhctl setup`을 씁니다
- [구성](docs/manual/ko/setup.md): 같은 일을 손으로 하는 방법, 전체가 함께 동작하는 방식, 프로젝트 추가, 문제 해결, 지우는 방법
- [명령](docs/manual/ko/commands.md): `nhctl` 명령이 하는 일과 거절하는 이유
- [설계](docs/design.md)(영어): 이슈, 라벨, 보드, 결정 기록, 봇의 규칙과 그 이유
- [개발](docs/development.md)(영어): 도구를 고칠 때의 테스트와 검사

## 개발

push하기 전에 `tools/check`를 실행합니다. 테스트를 돌리고, 비공개 정보와 깨진 링크, 영어 설명서와 한국어 설명서의 차이를 찾습니다. 네트워크, Keychain, 인스턴스가 없어도 됩니다. 자세한 것은 [docs/development.md](docs/development.md)에 있습니다.

## 라이선스

[MIT](LICENSE)
