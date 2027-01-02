<!-- Translated from README.md, SHA-256 ef2cfec6124b722e2a8c3707d3e37f5553364d7edaa401d2eff06171b40f558e -->

![AI 코딩 에이전트가 터미널에서 A-1 명세의 stale-epoch 상황을 어떻게 처리할지 묻는 화면. 선택지 네 개를 보여 주지만 어느 것도 설명하지 않는다.](docs/images/banner.png)

# needs-human

코딩 에이전트가 사람의 판단이 필요한 질문을 모아 두는 곳입니다. 모든 프로젝트의 질문, 승인, 작업 요청을 비공개 GitHub 저장소 하나에 모읍니다.

**macOS에서만 쓸 수 있습니다.** [Orca](https://orca.dev)는 있어도 되고 없어도 됩니다. Orca가 있으면 운영 봇이 질문한 에이전트에게 답을 전달하고, 없으면 답했다고 에이전트에게 직접 알려 줍니다.

[English](README.md)

## 만들게 된 배경

Codex나 Claude 같은 코딩 에이전트에게 일을 맡기면 중간중간 사람에게 판단을 묻습니다. 그런데 설명도 질문도 아주 짧고, 에이전트만 아는 맥락을 전제로 할 때가 많습니다. 위 그림의 질문이 바로 그런 예입니다. 무엇을 정해 달라는 것인지 이해하려면 세션을 거슬러 읽어야 합니다. 여러 세션에서 동시에 질문이 오면 어떤 질문이 남았는지, 무엇을 왜 그렇게 정했는지 추적하기도 어렵습니다. 그래서 이 도구를 만들었습니다.

에이전트는 사람의 결정이 필요한 질문을 배경과 선택지, 추천안과 근거까지 적어 GitHub 이슈로 올립니다. 사람은 한곳에서 읽고 답합니다. 답은 이슈에 기록으로 남고, Orca를 쓰면 운영 봇이 질문을 올린 에이전트에게 그 답을 전달합니다.

## 질문하고 답하는 흐름

1. 에이전트에게 결정이 필요해지면 배경, 선택지, 추천안을 적은 이슈를 등록하고 판단을 요청합니다.
2. 질문이 다른 프로젝트의 질문과 함께 보드의 Needs me 뷰에 나타납니다.
3. 이슈의 댓글이나 에이전트의 세션에서 평소 말투로 답합니다. 명령을 실행하거나 이슈를 닫을 필요는 없습니다.
4. 답이 이슈에 기록되고 이슈는 Decided로 닫힙니다. 에이전트는 답에 따라 일을 이어 갑니다. 댓글로 답했으면 운영 봇이 기록하고 에이전트에게 전달합니다. [Orca가 없으면](docs/manual/ko/setup.md#orca-없이-쓰기) 에이전트에게 답했다고 알려 주고, 에이전트가 그 댓글을 기록합니다.

[![Needs Human이라는 GitHub Projects 보드에서 Needs me 뷰를 연 화면. 사람의 답을 기다리는 결정 세 건과 승인 한 건이 우선순위, 유형, 프로젝트, 상태와 함께 표로 보인다.](docs/images/board-example.png)](docs/images/board-example.png)

*Needs me 뷰의 예입니다. 사람의 답을 기다리는 결정과 승인이 보입니다. 프로젝트와 이슈는 지어낸 것입니다. 누르면 원래 크기로 볼 수 있습니다.*

단계마다 어떤 명령을 쓰는지는 [명령으로 보는 예](docs/manual/ko/how-it-works.md#명령으로-보는-예)에 있습니다. [답을 전달하지 못할 때](docs/manual/ko/how-it-works.md#답을-전달하지-못할-때) 어떻게 되는지도 같은 문서에서 설명합니다.

## 하는 일

- **열린 질문을 한곳에서 봅니다.** 무엇이 답을 기다리는지, 얼마나 급한지, 무엇을 막고 있는지 보드에 나옵니다. 세션에서 물은 뒤 30분 동안 답이 없으면 에이전트가 그 질문을 이슈로 올리도록 규칙에 적혀 있습니다.
- **답이 기록으로 남습니다.** 답변 원문과 답한 시각, 다음에 할 일이 이슈에 남습니다. 마음이 바뀌면 가장 최근 답을 따릅니다.
- **결정은 사람이 합니다.** 에이전트는 명령줄 도구 `nhctl`로 이슈를 쓰고, `nhctl`은 사람의 답이 있어야만 결정을 확정합니다. [확인할 수 있는 것과 없는 것](docs/manual/ko/how-it-works.md#믿을-수-있는-것과-없는-것)은 따로 정리했습니다.
- **머지를 누가 할지 정할 수 있습니다.** 제안하는 규칙에서는 사람이 바로 그 머지를 승인하고 checks가 통과하면 PR을 만든 에이전트가 머지합니다. 에이전트에게 맡기지 않고 사람이 직접 머지하도록 정할 수도 있습니다.
- **일을 맡길 수도 있습니다.** 이슈로 작업을 요청하면 진행 상황과 결과가 같은 이슈에 남습니다.
- **영어와 한국어를 지원합니다.** 이슈에 쓰는 글과 이슈 양식에 적용됩니다. 도구의 출력은 영어입니다.

## 쓰기 전에 확인할 것

필요한 것:

- Mac. GitHub App의 키를 macOS Keychain에 두기 때문에 Linux에서는 동작하지 않습니다. Mac에서 실행한 Linux 컨테이너도 마찬가지입니다
- Python 3.11 이상, Xcode Command Line Tools, 이름과 이메일을 설정한 git
- 자기 계정으로 로그인하고 `repo`와 `project` 권한을 준 [GitHub CLI](https://cli.github.com)(`project`는 `gh auth refresh -s project`로 더합니다). GitHub Free로 충분합니다
- 답을 자동으로 전달하려면 Mac 한 대에서 실행하는 Orca. 없으면 [몇 가지를 직접 합니다](docs/manual/ko/setup.md#orca-없이-쓰기)

설치하면 이슈를 둘 비공개 저장소, 보드, 자기 GitHub App이 생깁니다. 쓸지 정하기 전에 다음을 알아 두세요.

- **등록된 에이전트는 모두 이 저장소의 이슈를 전부 읽을 수 있습니다.** 서로의 질문을 봐도 되는 프로젝트에만 씁니다.
- **Orca를 쓰면 이슈와 댓글의 내용이 Orca Cloud를 거치며,** 최대 7일 동안 남아 있을 수 있습니다. 이 Mac에 있는 봇의 폴더에도 남습니다. Orca와 에이전트가 쓰는 모델의 요금과 이용 조건은 따로 확인합니다.
- **세션에서 한 답은 원문을 확인할 수 없습니다.** 댓글이면 본인 계정으로 썼는지 `nhctl`이 확인합니다. 세션에서 답했으면 에이전트가 정확히 옮겨 적는다고 믿어야 합니다.
- **자기 `gh` 로그인을 씁니다.** 설치, 보드, 운영 봇에 필요합니다. 같은 macOS 사용자의 다른 프로그램도 이 로그인을 쓸 수 있고, Keychain에 있는 App의 키도 읽을 수 있습니다.
- **에이전트의 전역 지침 파일에 절 하나를 더합니다.** 모든 프로젝트의 에이전트가 읽는 파일입니다.
- **업데이트:** 운영 봇이 있으면 1시간 점검이 도구 폴더를 `release` 브랜치의 새 버전으로 자동으로 갱신합니다. [자동 갱신을 끄면](docs/manual/ko/operations.md#갱신) 봇이 새 버전을 알려 주고, 하라고 할 때만 갱신합니다. 봇이 없으면 `nhctl self-update`를 직접 실행합니다.

## 설치

먼저 도구를 받습니다. `<tool-dir>`은 다른 저장소 안에 있지 않은 새 폴더의 절대 경로입니다. 예를 들면 `/Users/alice/work/needs-human`입니다. 명령과 에이전트에게 하는 말의 `<tool-dir>`을 모두 자기 경로로 바꿉니다.

```bash
gh repo clone cozyhous/needs-human <tool-dir> -- --branch release
```

다음으로 코딩 에이전트와 이야기할 세션을 고릅니다. 이 Mac에서 연 일반 세션(예: 터미널)이 가장 좋고, Orca 봇의 Home Chat에서도 처음부터 끝까지 설치할 수 있습니다. 봇의 다른 채팅에서는 하지 않습니다([이유](docs/manual/ko/install.md#어느-세션에서-할지)).

그 세션에서 에이전트에게 아래와 같이 말합니다. 한국어로 "`<tool-dir>`에 있는 needs-human을 설치하려고 해. 그 폴더의 `skills/needs-human-setup/SKILL.md`를 읽고 따라 줘. 무엇이 바뀌는지, 내가 무엇을 정해야 하는지, 추천은 무엇인지부터 이야기하고, 내가 동의하기 전에는 아무것도 바꾸지 마."라고 해도 됩니다.

```text
Help me install needs-human. The tool is in <tool-dir>. Read skills/needs-human-setup/SKILL.md there and follow it.
Begin with the talk: what it changes, what I have to decide, and what you recommend. Change nothing before I agree.
```

에이전트는 먼저 운영 봇을 쓸지 등 정해야 할 것을 함께 이야기합니다. 그 뒤에는 단계마다 무엇이 바뀌는지 보여 주고 동의를 기다립니다. GitHub App 만들기처럼 직접 해야 하는 일도 몇 가지 있습니다.

직접 설치할 수도 있습니다.

- **설치 명령을 따라가며:** [설치 설명서](docs/manual/ko/install.md)에서 필요한 것과 정할 것을 읽고 [1단계](docs/manual/ko/install.md#1-nhctl)로 갑니다. clone은 이미 했습니다.
- **항목마다 직접:** [구성 설명서](docs/manual/ko/setup.md)에 단계마다 이유와 확인 방법이 있습니다. 2단계에서 clone은 빼고 `<tool-dir>/install.sh`를 실행한 뒤 이슈 저장소 만들기로 넘어갑니다.

`install.sh`는 이미 있는 `nhctl`을 바꾸지 않습니다. [이름이 같은 다른 프로그램](docs/manual/ko/setup.md#5-nhctl-설치)이 있기 때문입니다.

## 문서

| 문서 | 이럴 때 봅니다 |
| --- | --- |
| [설치](docs/manual/ko/install.md) | `install.sh`와 `nhctl setup`으로 설치할 때, 나중에 무엇을 바꿀 때, 단계가 멈췄을 때 |
| [직접 구성](docs/manual/ko/setup.md) | 어떤 단계를 손으로 할 때, 값을 그렇게 정하는 이유가 궁금할 때, Orca 없이 쓸 때 |
| [동작 방식](docs/manual/ko/how-it-works.md) | 명령으로 보는 예, 믿을 수 있는 것과 없는 것, 답이 오지 않을 때 어떻게 되는지 알고 싶을 때 |
| [감시](docs/manual/ko/watches.md) | 1시간 점검이 무엇을 보는지 알고 싶을 때, 선택 감시를 켤 때 |
| [운영](docs/manual/ko/operations.md) | 갱신하거나 프로젝트를 추가할 때, 문제를 해결할 때, 지울 때 |
| [명령](docs/manual/ko/commands.md) | `nhctl` 명령이 하는 일과 거절하는 이유를 찾을 때 |
| [설계](docs/design.md)(영어) | 이슈, 라벨, 보드, 기록, 봇의 규칙과 그 이유가 궁금할 때 |
| [기여](CONTRIBUTING.md)와 [개발](docs/development.md)(영어) | 문제를 알리거나, 도구를 고치고 테스트할 때 |

## 라이선스

[MIT](LICENSE)
