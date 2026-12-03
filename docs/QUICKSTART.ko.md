# agent-vm 빠른 시작

이 플러그인은 Claude 가 내 맥 화면이 아니라 **격리된 macOS VM** 안에서 화면을 보고 클릭·입력하게 해 준다. Claude 가 VM 안에서 일하는 동안 내 마우스와 키보드 포커스는 그대로 남는다.

## 필요한 것

- Apple silicon 맥이어야 한다. 미리 만든 VM 이미지를 쓰려면 맥이 macOS 15 이상이어야 한다(아래 「macOS 버전」 참고).
- 디스크 여유 공간이 40GB 이상, 메모리 여유가 6GB 이상이어야 한다.
- Claude Code 와 GitHub CLI(`gh`)가 설치되어 있어야 한다. 이 저장소는 비공개이므로, 저장소 주인에게 읽기 권한을 받은 GitHub 계정으로 `gh auth login` 을 해 둔다.

## 설치

```bash
gh api repos/joooonho/agent-vm/contents/install.sh -H "Accept: application/vnd.github.raw" | bash -s -- --with-citrix
```

이 명령 하나가 다음을 차례로 한다.

1. 마켓플레이스를 등록하고 플러그인을 설치한다.
2. lume(cua 프로젝트의 VM 관리 도구)과 uv 를 설치한다. lume 은 백그라운드 서비스 없이, 사용 통계 전송을 끈 채로 설치된다.
3. cua 가 공개한 macOS 이미지(약 18~21GB)를 받아 VM `agent-mac` 을 만든다. 설정 도우미를 넘기는 단계가 없다.
4. SSH 키 로그인, 비밀번호 없는 sudo, 절전 끄기, 시간대를 설정한다.
5. `--with-citrix` 를 주면 VM 안에 Citrix Workspace 를 설치한다. VDI 를 쓰지 않으면 이 옵션을 빼도 된다.

끝나면 Claude Code 를 다시 열고 "vm_doctor 돌려 봐" 라고 해서 모든 항목이 OK 인지 확인한다.

## 쓰는 법

Claude Code 에서 "VM 에서 ○○ 해 줘" 처럼 요청한다. Claude 는 VM 화면을 찍어 보고, 클릭하고, 입력한 뒤 다시 찍어서 결과를 확인한다.

- VM 화면을 내가 직접 보려면 맥의 「화면 공유」 앱에서 `vnc://127.0.0.1:<포트>` 를 연다. 포트와 비밀번호는 `lume get agent-mac` 의 `vncUrl` 에 나온다.
- 비밀번호는 맥 키체인에 넣어 두고 Claude 에게 서비스 이름만 알려 준다. Claude 는 `vm_type_secret` 도구로 값을 직접 꺼내 입력하므로, 비밀번호가 대화에 남지 않는다.

  ```bash
  security add-generic-password -U -s <서비스 이름> -a <계정> -w
  ```

- 여러 Claude 세션이 동시에 VM 을 조작하지 못하도록 잠금이 걸린다. 한 세션이 클릭·입력을 시작하면 다른 세션은 화면 보기와 SSH 만 할 수 있다.

## macOS 버전

| 내 맥(호스트) | VM 에 쓰는 이미지 |
|---|---|
| macOS 26(Tahoe) 이상 | `macos-tahoe-vanilla`(macOS 26) |
| macOS 15(Sequoia) | `macos-sequoia-vanilla`(macOS 15) |
| macOS 13~14 | 미리 만든 이미지를 쓸 수 없다. Claude 에게 "agent VM 을 IPSW 로 만들어 줘" 라고 해서 `vm-setup` 스킬의 수동 절차를 따른다. |

- 설치 스크립트가 호스트 버전을 보고 이미지를 자동으로 고른다.
- VM 의 macOS 는 호스트보다 새 버전일 수 없다. 호스트의 가상화 기능이 지원하는 버전까지만 돌아간다.
- Intel 맥은 지원하지 않는다.
- 화면 조작 방식(VNC)은 VM 의 macOS 버전과 상관없이 같다. 다만 VM 안의 앱 화면 구성은 버전마다 조금씩 다를 수 있다.

## 문제가 생기면

| 증상 | 할 일 |
|---|---|
| 무엇이 문제인지 모르겠다 | Claude 에게 `vm_doctor` 를 돌리게 한다. 빠진 것과 할 일을 알려 준다. |
| "Another agent is driving this VM" | 다른 Claude 세션이 VM 을 쓰는 중이다. 그 세션이 끝나기를 기다린다. 지금 세션이 VM 을 넘겨받아야 한다면, Claude 에게 넘겨받아도 된다고 분명히 말한다. |
| 사내망에서 VM 안 HTTPS 가 실패한다 | 회사 루트 인증서를 신뢰로 넣는다: `scripts/create-vm.sh --trust-cert <루트.pem>` 을 실행한 뒤, VM 화면에 뜬 승인 창을 승인한다. |
| Citrix 화면이 멈췄다 | 이 증상은 Citrix 창을 전체 화면(초록 버튼)으로 바꾸면 생긴다. Claude 에게 Citrix Viewer 를 끄고 다시 열게 한다. |

## 지울 때

```bash
lume stop agent-mac && lume delete agent-mac
claude plugin uninstall agent-vm@agent-vm
rm -rf ~/.config/agent-vm ~/.cache/agent-vm ~/.ssh/agent-mac_ed25519*
```
