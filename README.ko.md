<!-- Translated from README.md, SHA-256 0f5c52b89ac40b441017bd0e73a604c70781db5b09dbc5f6f5a46861b3c16c8b -->

![AI 코딩 에이전트가 터미널에서 A-1 명세의 stale-epoch 상황을 어떻게 처리할지 묻는 화면. 선택지 네 개를 보여 주지만 어느 것도 설명하지 않는다.](docs/images/banner.png)

# needs-human

코딩 에이전트가 사람의 판단이 필요한 질문을 모아 두는 곳입니다. 모든 프로젝트의 질문, 승인, 작업 요청을 비공개 GitHub 저장소 하나에 모읍니다.

[English](README.md)

## 만들게 된 배경

Codex나 Claude 같은 코딩 에이전트에게 일을 맡기면 중간중간 사람에게 판단을 묻습니다. 그런데 설명도 질문도 아주 짧고, 에이전트만 아는 맥락을 전제로 할 때가 많습니다. 위 그림의 질문이 바로 그런 예입니다. 무엇을 정해 달라는 것인지 이해하려면 세션을 거슬러 읽어야 합니다. 여러 세션에서 동시에 질문이 오면 어떤 질문이 남았는지, 무엇을 왜 그렇게 정했는지 추적하기도 어렵습니다. 그래서 이 도구를 만들었습니다.

에이전트는 사람의 결정이 필요한 질문을 배경과 선택지, 추천안과 근거까지 적어 GitHub 이슈로 올립니다. 사람은 한곳에서 읽고 답합니다. 답은 이슈에 기록으로 남고, 운영 봇은 질문을 올린 에이전트에게 그 답을 전달합니다.

## 하는 일

- **열린 질문을 한곳에서 봅니다.** 질문마다 배경, 선택지, 추천안을 적은 이슈가 하나씩 있습니다. GitHub Projects 보드에서 모든 프로젝트의 질문을 함께 보고, 무엇이 답을 기다리는지, 얼마나 급한지, 무엇을 막고 있는지 알 수 있습니다. 에이전트에게 주는 규칙에는 세션에서 물은 뒤 30분 동안 답이 없으면 직접 그 질문을 이슈로 올리고(시간은 바꿀 수 있습니다), 머지 승인만 남은 PR이 있으면 바로 승인 요청 이슈를 만들라고 적혀 있습니다. 그렇게 하지 않은 세션을 찾는 운영 봇의 점검은 선택입니다. 모두 설치한 뒤에 시작한 세션부터 적용됩니다.
- **답이 기록으로 남습니다.** 댓글로 답해도 되고 에이전트의 세션에서 답해도 됩니다. 어느 쪽이든 답변 원문과 답한 시각, 다음에 할 일이 이슈에 남습니다. 마음이 바뀌면 가장 최근 답을 따릅니다.
- **결정은 사람이 합니다.** 에이전트는 GitHub App을 쓰는 명령줄 도구 `nhctl`로 이슈를 올리고 고칩니다. 사람의 답이 있어야만 `nhctl`이 결정을 확정합니다. GitHub 댓글로 답했으면 본인 계정으로 쓴 댓글인지 확인합니다. 세션에서 답했으면 답변 원문과 답한 곳, 시각을 적게 하지만 실제로 그렇게 말했는지는 확인하지 못합니다. 이 부분은 에이전트가 정확히 옮겨 적는다고 믿어야 합니다. 같은 `gh` 로그인을 쓰는 프로그램도 본인 이름으로 글을 쓸 수 있습니다.
- **머지를 누가 할지 정할 수 있습니다.** 제안하는 규칙에서는 사람이 바로 그 머지를 승인하고 checks가 통과하면 PR을 만든 에이전트가 ready 전환과 머지를 합니다. 둘 다 직접 하도록 정할 수도 있습니다.
- **물어본 세션에 답을 전합니다.** [Orca](https://orca.dev)의 운영 봇이 답을 알아채고, 기록하고, 물어본 에이전트의 세션에 전달합니다. 매시 정각에는 놓친 것이 있는지 점검하고 보드, 도구, 스킬을 최신으로 맞춥니다.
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

- macOS만 지원합니다. GitHub App의 개인 키를 macOS Keychain에 두기 때문에 Linux에서는 동작하지 않습니다. Mac에서 Docker로 실행한 Linux 컨테이너에서도 동작하지 않습니다.
- Python 3.11 이상, Xcode Command Line Tools, 이름과 이메일을 설정한 git. `nhctl`에 필요한 Python 패키지 두 개는 `install.sh`가 내려받습니다.
- [GitHub CLI](https://cli.github.com). 자기 계정으로 로그인하고 `repo`와 `project` 권한이 있어야 합니다. `gh auth login`, 이어서 `gh auth refresh -s project`를 실행합니다.
- 이슈를 둘 비공개 저장소, Projects 보드, 직접 만든 GitHub App. 셋 다 설치하면서 만들고, GitHub Free로 충분합니다. App은 이 저장소 하나의 이슈만 읽고 씁니다. 설치, 보드, 운영 봇에는 자기 `gh` 로그인도 씁니다.
- 서로의 질문을 봐도 되는 프로젝트들. 등록된 에이전트는 이 저장소의 이슈를 모두 읽을 수 있습니다. 같은 macOS 사용자의 다른 프로그램도 Keychain에 있는 App의 키를 읽을 수 있습니다.
- 답을 자동으로 전달하려면 Mac 한 대에서 실행하는 Orca. 이때 이슈와 댓글의 내용이 Orca Cloud를 거치며, 최대 7일 동안 남아 있을 수 있습니다. 이 Mac에 있는 봇의 폴더에도 남습니다. Orca와 에이전트가 쓰는 모델의 요금과 이용 조건은 따로 확인합니다. 매시 정각 점검은 스크립트를 먼저 실행하고, 할 일이 있을 때만 봇을 깨웁니다. 댓글을 달거나 이슈를 바꿔도 봇이 실행됩니다. Orca가 없어도 `nhctl`로 등록하고 읽고 기록할 수 있습니다. 이때 [건너뛸 것과 직접 할 일](docs/manual/ko/setup.md#orca-없이-쓰기)은 구성 설명서에 있습니다.

## 설치

먼저 도구를 받습니다. `<tool-dir>`은 다른 저장소 안에 있지 않은 새 폴더의 절대 경로입니다. 예를 들면 `/Users/alice/work/needs-human`입니다. 명령과 에이전트에게 하는 말의 `<tool-dir>`을 모두 자기 경로로 바꿉니다.

```bash
gh repo clone cozyhous/needs-human <tool-dir> -- --branch release
```

그다음 코딩 에이전트에게 아래와 같이 말합니다. 한국어로 "`<tool-dir>`에 있는 needs-human을 설치하려고 해. 그 폴더의 `skills/needs-human-setup/SKILL.md`를 읽고 따라 줘. 무엇이 바뀌는지, 내가 무엇을 정해야 하는지, 추천은 무엇인지부터 이야기하고, 내가 동의하기 전에는 아무것도 바꾸지 마."라고 해도 됩니다.

```text
Help me install needs-human. The tool is in <tool-dir>. Read skills/needs-human-setup/SKILL.md there and follow it.
Begin with the talk: what it changes, what I have to decide, and what you recommend. Change nothing before I agree.
```

에이전트는 먼저 설치하면 무엇이 만들어지고 직접 할 일이 무엇인지 설명합니다. 그다음 운영 봇을 쓸지, 어느 프로젝트부터 시작할지, 에이전트가 따를 규칙을 어느 파일에 넣을지, 어떤 언어를 쓸지 함께 정합니다. 선택지마다 무엇이 달라지는지와 추천을 말해 줍니다. 정한 것을 요약해 보여 주고, 동의하면 시작합니다.

그 뒤에는 단계마다 무엇이 바뀌는지 보여 주고 동의를 기다립니다. 저장소, 라벨, 보드, 이슈 양식, 스킬, 규칙, 자동화가 이렇게 만들어집니다. 규칙 단계에서는 에이전트의 전역 지침 파일에 절 하나가 들어갑니다. 모든 프로젝트의 에이전트가 읽는 파일이므로 이 절은 따로 논의합니다. GitHub App 만들기처럼 직접 해야 하는 일도 몇 가지 있습니다. App의 키는 에이전트와의 대화에 나오지 않습니다. 운영 봇을 쓰면 마지막에 질문 하나를 처음부터 끝까지 보내 시험합니다. 다음 정각을 기다리므로 한 시간까지 걸릴 수 있습니다.

직접 설치할 수도 있습니다.

- **설치 명령을 따라가며.** [설치 설명서](docs/manual/ko/install.md)의 맨 앞에 필요한 것과 정할 것이 있습니다. clone은 이미 했으므로 그다음 [1단계](docs/manual/ko/install.md#1-nhctl)로 갑니다. `<tool-dir>/install.sh`를 실행하고, 이어서 `~/.local/bin/nhctl setup status`를 실행하면 다음 단계를 알려 줍니다.
- **항목마다 직접.** [구성 설명서](docs/manual/ko/setup.md)에 단계마다 이유와 확인 방법이 있습니다. 2단계에서 도구 폴더의 clone은 이미 했습니다. `<tool-dir>/install.sh`를 실행하고 이슈 저장소 만들기로 넘어갑니다.

`install.sh`는 도구 폴더 안에 Python 패키지 두 개를 설치하고 `~/.local/bin/nhctl` 링크를 만듭니다. 이미 있는 `nhctl`은 바꾸지 않습니다. [이름이 같은 다른 프로그램](docs/manual/ko/setup.md#5-nhctl-설치)이 있기 때문입니다.

## 간단한 예

에이전트에게 결정이 필요합니다. 이 에이전트는 `app`이라는 키로 등록한 프로젝트의 폴더에서 일합니다. 그래서 그 폴더에서 `nhctl whoami`를 실행하면 자기 Agent ID가 나옵니다. 이슈 저장소는 `alice/inbox`입니다. 먼저 비어 있는 본문 뼈대를 만듭니다.

```bash
nhctl issue template --type decision > body.md
```

에이전트가 `body.md`에 배경, 선택지, 추천안을 적습니다. 여기서 A안은 데이터 접근 코드를 별도 서비스로 실행하는 계층으로 옮기는 것이고, B안은 쿼리를 지금 자리에 두고 서비스를 늘리지 않는 것입니다. 그다음 질문을 등록합니다. `P1`은 이번 작업 주기 안에 답이 필요하다는 뜻이고, `--blocking`은 이 질문 때문에 작업이 멈췄다는 뜻입니다.

```bash
nhctl issue create --type decision --project app --priority P1 --blocking \
  --title "데이터 접근 계층을 따로 둘까요?" --body-file body.md
```

`issue create`는 새 이슈의 번호와 주소를 출력합니다. 여기서는 `#42`입니다. 에이전트는 명령에 저장소 이름까지 붙여 적고 판단을 요청합니다.

```bash
nhctl decision request inbox#42 --body "운영 비용이 적은 B안을 추천합니다."
```

이 명령은 상태를 Needs Human으로 바꾸고 답할 사람을 멘션합니다. 이제 보드의 Needs me 뷰에도 이 질문이 보입니다.

[![Needs Human이라는 GitHub Projects 보드에서 Needs me 뷰를 연 화면. 사람의 답을 기다리는 결정 세 건과 승인 한 건이 우선순위, 유형, 프로젝트, 상태와 함께 표로 보인다.](docs/images/board-example.png)](docs/images/board-example.png)

*Needs me 뷰의 예입니다. 사람의 답을 기다리는 결정과 승인이 보입니다. 프로젝트와 이슈는 지어낸 것입니다. 누르면 원래 크기로 볼 수 있습니다.*

이슈 `inbox#42`를 읽고 댓글이나 에이전트의 세션에서 평소 말투로 답합니다. 명령을 실행하거나 이슈를 닫지 않습니다. 운영 봇이 없을 때만, 댓글로 답한 뒤 에이전트에게 답했다고 알려 줍니다. 세션에서 답했으면 에이전트가 다음 명령으로 기록하고, 이슈는 Decided로 닫힙니다.

```bash
nhctl decision relay inbox#42 --quote "B로 가자. 운영 비용이 더 중요해." \
  --source "app-main 터미널" --at "2030-01-15 22:10 +01:00" \
  --decision "B안" --action "B안으로 구현한다"
```

GitHub에서 답했으면 운영 봇이 댓글 ID로 답을 기록하고 에이전트에게 전달합니다. 에이전트는 행동하기 전에 `nhctl decision show inbox#42`로 기록을 확인합니다.

## 답을 전달하지 못할 때

- 운영 봇은 답을 전달하는 시점에 에이전트의 세션을 찾습니다. 맞는 세션이 없거나 둘 이상이면 추측해서 보내지 않습니다. 이유를 이슈에 적고, 답한 사람에게 알립니다. 답은 이슈에 남아 있지만 나중에 자동으로 다시 보내지는 않습니다. 에이전트의 세션을 연 뒤 `nhctl decision show inbox#42`를 실행하게 합니다.
- Orca가 없으면 답이 자동으로 전달되지 않습니다. 에이전트에게 답했다고 말해 줍니다. 에이전트가 이슈의 댓글을 읽고, 결정 요청(Decision)이나 승인 요청(Approval)이면 `nhctl decision relay`로 기록합니다. needs-human 자체에 관한 이슈의 답은 직접 기록합니다([Orca 없이 쓰기](docs/manual/ko/setup.md#orca-없이-쓰기)).
- webhook은 유실될 수 있습니다. 매시 정각 점검은 답할 사람(오너)이 마지막으로 댓글을 단 열린 이슈를 찾습니다. 댓글에 계속 반응이 없으면 [이벤트를 다시 보냅니다](docs/manual/ko/setup.md#13-문제-해결).

## 문서

- [설치](docs/manual/ko/install.md): 빈 계정에서 시작해 운영 봇을 실행하기까지. `install.sh`와 `nhctl setup`을 씁니다
- [구성](docs/manual/ko/setup.md): 같은 일을 손으로 하는 방법, 전체가 함께 동작하는 방식, 프로젝트 추가, 문제 해결, 지우는 방법
- [명령](docs/manual/ko/commands.md): `nhctl` 명령이 하는 일과 거절하는 이유
- [설계](docs/design.md)(영어): 이슈, 라벨, 보드, 결정 기록, 봇의 규칙과 그 이유
- [기여](CONTRIBUTING.md)(영어): 문제를 알리고 변경을 보내는 방법
- [개발](docs/development.md)(영어): 도구를 고칠 때의 테스트와 검사

## 개발

문제를 알리는 방법, 개발 환경 준비, PR을 여는 방법은 [CONTRIBUTING.md](CONTRIBUTING.md)(영어)에 있습니다. push하기 전에 `tools/check`를 실행합니다. 테스트를 돌리고, 비공개 정보와 깨진 링크, 영어 설명서와 한국어 설명서의 차이를 찾습니다. 네트워크, Keychain, 인스턴스가 없어도 됩니다. 자세한 것은 [docs/development.md](docs/development.md)에 있습니다.

## 라이선스

[MIT](LICENSE)
