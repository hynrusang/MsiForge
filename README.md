# MSI Forge

`target/`에 준비된 Windows 배포물을 분석해 WiX 기반 MSI를 생성하는 개발용 packaging tool입니다.
MSI Forge 자체는 배포하지 않으며 Windows에서 `launcher.pyw`로 실행합니다.

## 사용 방법

```text
py -m pip install -r requirements.txt
py launcher.pyw
```

필수 환경:

- Windows
- Python + `requirements.txt`
- Microsoft Edge WebView2 Runtime
- .NET 8 SDK
- 필요한 Visual Studio / Build Tools C++ Redist files

WiX Toolset과 extension/cache는 MSI Forge가 `.installer_tools/`에서 직접 관리합니다.

## 입력 구조

`target/`은 개발자가 준비한 최종 packaging input입니다. MSI Forge는 staging/copy하지 않고 직접 읽으므로 분석 또는 빌드 중에는 `target/`을 수정하지 않습니다.

maker가 만든 `build/` 결과를 그대로 `target/`에 복사할 수 있습니다. 프로그램 파일과 packaging metadata JSON이 같은 최상위 폴더에 있어도 됩니다.

### Single

`target/` 루트의 프로그램 하나를 설치합니다. EXE가 여러 개면 Web UI에서 주 실행 파일을 선택합니다.

```text
target/
├─ Product.exe
├─ helper.dll
├─ resource.dat
└─ Product.json
```

### Suite

`target/` 최상위의 각 프로그램 폴더를 독립 Feature로 취급합니다. 각 maker가 만든 metadata JSON은 `target/` 바로 아래에 함께 둘 수 있습니다.

```text
target/
├─ AppA/
│  ├─ AppA.exe
│  └─ data.json
├─ AppA.json
├─ AppB/
│  ├─ AppB.exe
│  └─ helper.dll
└─ AppB.json
```

설치 layout:

- `subfolders`: 프로그램별 최상위 폴더 유지
- `flat`: 각 프로그램의 내용을 package root에 통합

`flat`에서 destination path가 충돌하면 빌드 전에 실패합니다.
모드는 실행할 때 항상 `auto`로 시작하며 필요하면 Web UI에서 `single` 또는 `suite`로 변경합니다.

## Packaging metadata

MSI Forge는 **`target/` 바로 아래의 `*.json`만** metadata 후보로 읽습니다. 하위 폴더의 JSON은 검사하지 않고 일반 payload로 취급합니다.

현재 MSI Forge가 인식하는 schema identifier는 다음과 같습니다.

```json
{
  "$schema": "urn:msiforge:msi-builder:metadata",
  "remove_on_uninstall": [
    "%LOCALAPPDATA%/Your Company/Your App"
  ]
}
```

동작 규칙:

- root JSON의 `$schema`가 `urn:msiforge:msi-builder:metadata`와 정확히 일치하면 packaging metadata로 인식합니다.
- 인식한 metadata JSON은 MSI payload에 포함하지 않습니다.
- `$schema`가 없거나 다른 정상 JSON은 일반 payload로 그대로 설치합니다.
- `target/` 바로 아래 JSON의 문법이 깨져 있으면 schema를 판별할 수 없으므로 분석에 실패합니다.
- 인식한 metadata 파일별 내용과 전체 JSON에서 중복 제거한 최종 `remove_on_uninstall` 병합 결과를 Web UI 분석 화면에 표시합니다.

현재 `remove_on_uninstall`은 `%LOCALAPPDATA%` 아래의 명시적인 하위 경로만 지원합니다. 절대 경로, `..`, `%LOCALAPPDATA%` 자체, 다른 환경 변수는 허용하지 않습니다.

```json
{
  "$schema": "urn:msiforge:msi-builder:metadata",
  "remove_on_uninstall": [
    "%LOCALAPPDATA%/Your company here/AppA",
    "%LOCALAPPDATA%/Your company here/AppB"
  ]
}
```

여러 metadata JSON의 경로는 하나로 합치며 중복 경로는 한 번만 반영합니다. 해당 경로는 **사용자가 제품을 일반 uninstall할 때 재귀적으로 제거**하고, Major Upgrade 과정에서 이전 MSI가 제거될 때는 보존합니다.

이 기능이 필요한 MSI에서만 MSI Forge가 `WixToolset.Util.wixext`를 준비하고 사용합니다.

## 바로가기와 작업 표시줄

Start Menu와 Desktop 바로가기는 MSI advertised shortcut을 사용하지 않고 설치된 주 EXE를 직접 target으로 하는 일반 Windows shortcut으로 생성합니다.

Windows Installer component는 다음 책임으로 분리합니다.

```text
EXE / payload component
→ Program Files의 파일만 소유
→ 설치 파일을 KeyPath로 사용

Start Menu / Desktop shortcut component
→ 사용자 shortcut만 소유
→ 설치된 EXE를 [#FileId]로 직접 target
→ HKCU registry value를 KeyPath로 사용
```

non-advertised shortcut을 EXE file component 안에 다시 넣지 않습니다. 사용자 shortcut과 per-machine 파일을 같은 component에 섞으면 Windows Installer의 ICE43/ICE57 validation 계약을 위반합니다.

별도의 `AppUserModelID`는 현재 authoring하지 않습니다. 작업 표시줄에서는 일반 direct shortcut과 실행 EXE의 기본 Windows Shell identity를 사용합니다.

## Package identity

`UpgradeCode`는 Web UI에서 자동/수동 방식을 선택합니다.

- 자동: `package.name` 기반 deterministic UUIDv5
- 수동: 사용자가 입력한 UUID 사용
- 자동으로 전환해도 마지막 수동 UUID는 보존

자동 모드에서는 같은 package name이 항상 같은 `UpgradeCode`를 만듭니다. 이름을 바꿨다가 되돌리면 이전 값으로 돌아오며 대소문자 차이는 같은 이름으로 취급합니다.

사용자 선택은 다음 canonical 경로에 저장합니다.

```text
%LOCALAPPDATA%\MSI Forge\settings.json
```

설정 파일이 없으면 자동 모드와 빈 수동값으로 시작하며, 실제 설정 변경이 있을 때만 파일을 생성합니다.

`ProductCode`는 현재 package definition에서 deterministic하게 계산합니다. 버전, architecture, culture, package name, install path, Single/Suite mode, Suite layout 및 `UpgradeCode`가 달라지면 다른 ProductCode가 생성될 수 있습니다.

MSI version은 Windows Installer의 3-field 비교 규칙을 사용합니다. `1.2.3.0`은 `1.2.3`으로 정규화하며 네 번째 값은 `0`만 허용합니다.

## 패키지 아이콘

Suite 아이콘은 `.ico`를 선택하는 순간 검증하고 bytes snapshot으로 가져옵니다. 이후 원본 파일의 삭제/변경 여부에는 의존하지 않습니다.

빌드 시 snapshot을 `.installer_build/PackageIcon.ico`로 materialize하여 WiX 입력으로 사용합니다.

## VC Runtime

MSI Forge는 `target/`의 일반 Windows `.exe` / `.dll` PE Import Table과 Delay Import Table을 분석합니다.

지원 계열:

- VC10 / Visual C++ 2010
- VC11 / Visual C++ 2012
- VC12 / Visual C++ 2013
- VC14 / Visual C++ 2015+

필요한 Runtime DLL은 Visual Studio / Build Tools의 `VC\Redist`에서 찾아 application-local payload로 포함합니다.
`vc_redist.exe`, Runtime registry detection, Runtime 설치 CustomAction은 사용하지 않습니다.

PyInstaller one-file EXE 내부 dependency는 MSI Forge가 해석하지 않습니다. MSI Forge는 `target/`에서 실제로 보이는 `.exe` / `.dll`만 분석합니다.

## 빌드 파일

```text
.installer_tools/
    MSI Forge가 소유하는 WiX tool / extension / cache
    빌드 후에도 유지

.installer_build/
    현재 build attempt의 임시 workspace
    WXS와 임시 icon 등을 생성
    성공/실패 후 삭제

build/
    최종 MSI output
```

`.installer_build/`는 빌드 시작 시 기존 내용을 제거하고 새로 생성합니다. 성공과 실패 모두 종료 시 삭제하며, cleanup 실패만으로 이미 성공한 MSI를 실패 처리하지 않습니다.

기존 MSI output은 실제 새 MSI build를 시작할 때 제거합니다. 실패 후 partial output은 삭제하며 이전 MSI를 별도로 backup/restore하지 않습니다.

## config.json

정적 설정은 `resource/config.json`에서 읽으며 프로그램 시작 시 한 번만 로드합니다. 실행 중 config hot reload는 하지 않습니다.

```json
{
  "app": {
    "name": "MSI Forge"
  },
  "package": {
    "name": "Your Package Here",
    "version": "1.0.2.0",
    "publisher": "Your Company"
  },
  "paths": {
    "install_path": "Your Package Identity Here",
    "output": "build"
  },
  "shortcuts": {
    "desktop": true,
    "start_menu": true
  },
  "installer": {
    "culture": "ko-KR"
  }
}
```

`app.name`은 MSI Forge WebView의 표시 이름이고 `package.name`은 생성되는 MSI 제품 이름입니다. UpgradeCode 선택, package mode, 프로그램별 uninstall metadata는 `config.json`에 저장하지 않습니다.

## 코드 책임

```text
launcher.pyw          Windows bootstrap / startup error
source/app.py         pywebview API / build state / window lifetime
source/config.py      정적 config parsing / validation
source/settings.py    UpgradeCode 사용자 설정 persistence
source/metadata.py    target root packaging metadata parsing / validation
source/package.py     Single/Suite 분석 / package identity
source/planning.py    build input orchestration
source/layout.py      설치 destination mapping / metadata payload exclusion
source/pe.py          PE metadata 분석
source/dependency.py  VC Runtime requirement 분석
source/runtime.py     VC\Redist resolution
source/wix.py         WiX source / uninstall cleanup 생성
source/build.py       build / artifact lifecycle
source/toolchain.py   local WiX ownership
```

`resource/web/module.js`는 공통 DOM/Fragment runtime이며 앱별 정책을 넣지 않습니다.

## 유지보수 원칙

- Windows 전용 계약을 내부에서 반복 검사하지 않습니다.
- Web UI와 Python 사이에서 우리 코드가 보장하는 타입을 중복 검증하지 않습니다.
- config, settings, filesystem, PE, metadata JSON, 수동 UUID처럼 실제 외부 경계는 검증합니다.
- `TARGET_DIR`, `.installer_build`, `.installer_tools`는 canonical path로 사용하며 사용하지 않는 path override를 만들지 않습니다.
- packaging metadata는 `target/` root JSON의 schema identifier로 판별하며 별도 metadata 디렉터리나 filename mapping을 두지 않습니다.
- non-advertised shortcut은 payload file component와 분리하고 HKCU registry KeyPath를 가진 전용 component에서 생성합니다.
- 분석 결과는 Build에서 재사용하지 않습니다. Build는 시작 시 현재 `target/`과 metadata를 다시 분석합니다.
- build operation을 수락한 순간부터 preparation과 실제 WiX build가 끝날 때까지 하나의 build attempt로 취급합니다.
