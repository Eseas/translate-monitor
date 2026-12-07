# Translate Monitor

화면의 지정한 영역을 계속 읽어서, 일본어 문장을 번역하고 단어·활용·한자를 풀어주는 학습 도우미.

> **macOS 전용입니다.** Windows·Linux에서는 동작하지 않습니다.
> 화면 글자 인식(Vision), 기기 내 번역(Translation), 창 표시·단축키(AppKit·Carbon)를 모두 macOS 기능으로 만들었기 때문입니다.

## 예시 화면

| 위치별 자막 (번역) | 위치별 자막 (원문+번역) |
|---|---|
| ![](docs/screenshots/1_위치별_자막.png) | ![](docs/screenshots/2_원문+번역_자막.png) |

| 오버레이 (덩어리별) | 상세 창 |
|---|---|
| ![](docs/screenshots/3_오버레이_덩어리별.png) | ![](docs/screenshots/4_상세창.png) |

실제 인식·분석·Apple 번역 결과로 만든 화면입니다 (`.venv/bin/python docs/demo/make_screenshots.py`로 다시 만들 수 있음).
오버레이와 자막 창은 화면 캡처에서 제외되므로 일반 스크린샷에는 찍히지 않습니다.

## 동작 방식

```
화면 영역 캡처 (1초마다, 바뀔 때만)
  → macOS Vision OCR                         ┐
  → 형태소 분석 (원형·활용·히라가나)            │ 모두 기기 안에서, 무료·오프라인
  → 사전: 한자 한국음, 단어 뜻(영어)            │ (기본 모드)
  → Apple 기기 내 번역 (일본어 → 한국어)        ┘
  → [Claude] 버튼을 누를 때만: 자연스러운 번역 + 문법 뉘앙스 + 한자 훈음/암기 요령 (유료)
```

### 무료(오프라인)로 되는 것

| 기능 | 출처 |
|---|---|
| 문장 번역 | Apple Translation (macOS 15+, 처음 한 번 일본어·한국어 모델 다운로드) |
| 한자 한국음 (簡 간, 単 단) | KANJIDIC2 |
| 음독 단어의 한자음 (簡単 → 간단, 料理 → 요리) | KANJIDIC2 + 음독 판별 + 두음법칙 |
| 단어 뜻 | JMdict (영어 풀이) |
| 원형·활용 분해·히라가나 | UniDic |

Claude는 오버레이의 **Claude** 버튼(상세 창은 **Claude 설명**)을 누를 때만 호출합니다. **Claude 자동**을 켜면 예전처럼 화면이 바뀔 때마다 호출합니다.

**번역 모델 다운로드**: 처음 실행하면 "일본어→한국어 번역 모델" 창이 뜹니다. 거기서 다운로드하거나, 시스템 설정 → 일반 → 언어 및 지역 → 번역 언어에서 일본어와 한국어를 받으세요.

## 요구 사항

- **macOS 15 (Sequoia) 이상**, **Apple Silicon (M1 이상)**. Apple 기기 내 번역이 macOS 15부터 지원됩니다.
- Homebrew의 **Python 3.13** (`brew install python@3.13`)
- **Xcode Command Line Tools** (`xcode-select --install`): 번역 도우미와 앱 실행 파일을 빌드할 때 필요합니다.
- Claude 엔진을 쓸 때만: Anthropic 계정 (`ant auth login` 또는 `ANTHROPIC_API_KEY`)

## 실행

```bash
ant auth login        # Claude를 쓸 때만 (또는 ANTHROPIC_API_KEY 설정)
./build_app.sh        # → "Translate Monitor.app" 생성 (한 번만)
```

`Translate Monitor.app`을 더블클릭하세요. Dock에 고정하거나 /Applications로 옮겨도 되지만, 이 프로젝트 폴더는 그대로 두세요.
터미널에서 바로 실행: `./run.sh` (오버레이 앱) / `./run.sh app` (브라우저 모드)

처음 실행 시:
1. **화면 기록 권한**: 첫 실행 때 권한 요청이 뜹니다. 오버레이의 **설정 열기** → 화면 및 시스템 오디오 기록에서 `Translate Monitor`를 켜고 → **다시 시작**. 권한이 없으면 macOS가 배경화면만 넘겨주며, 오버레이에 "화면 기록 권한 필요"가 표시됩니다.
   `./build_app.sh`로 앱을 다시 만들면 macOS가 새 앱으로 인식하므로 권한을 껐다 다시 켜야 할 수 있습니다.
2. 오버레이의 **영역** 버튼(또는 어디서든 **⌃⌥R**) → 화면이 어두워지면 일본어가 나오는 부분을 드래그. 오버레이는 그 영역 바로 아래(공간이 없으면 위)에 자동으로 붙습니다.
3. **상세** 창의 **내 단어장**에 소리로 아는 단어를 히라가나로 붙여넣기 (예: `かんたん たべる べんきょう`).

## 오버레이

- 항상 위에 떠 있고, 전체화면 영상·게임 위에도 보이며, 모든 데스크톱(Space)에 따라옵니다.
- 오버레이와 상세 창은 **화면 캡처에서 제외**되므로 영역 위에 겹쳐 놓아도 자기 자신을 읽지 않습니다.
- 윗줄을 잡고 끌어서 이동. 버튼: `가− 가+` 글자 크기 · `ふ` 히라가나 방식 · `◐` 배경 투명도 · `Claude` 자세한 설명 · `⏸` 일시정지 · `영역` 드래그로 선택 · `전체` 전체화면 전환 · `자막` 위치별 자막 · `▾` 접기 · `상세` · `✕` 종료.
- **덩어리별 표시**: 화면에서 떨어져 있는 문단·말풍선을 따로 묶어, 오버레이에 덩어리마다 원문과 번역을 나눠 보여줍니다.
- **위치별 자막**: 화면의 각 문구 바로 아래(공간이 없으면 위)에 번역 칸이 뜹니다. 클릭은 그대로 아래 앱으로 통과합니다.
  `자막` 버튼으로 **번역 → 원문+번역(히라가나 포함) → 끔** 순서로 바뀝니다. 자막만 보고 싶으면 `▾`로 오버레이를 접으세요.
- 영역은 **필요한 부분만** 잡는 게 좋습니다. 화면 전체를 잡으면 메뉴·아이콘 같은 것까지 읽어 느려지고 잡음이 섞입니다.
- 단어를 클릭하면 오버레이 아래에 원형·읽기·뜻·한자 훈음·활용 사슬이 나오고, 상세 창에서도 같은 단어가 선택됩니다.
- 로그 파일: 홈 폴더의 `Library/Logs/TranslateMonitor.log`

## 단축키

다른 앱을 쓰는 중에도 동작합니다. 시스템 단축키 등록 방식이라 손쉬운 사용·입력 모니터링 권한이 필요 없습니다.

| 단축키 | 동작 |
|---|---|
| **⌃⌥R** (Control+Option+R) | 마우스가 있는 화면이 어두워지고, 드래그해서 읽을 영역을 고릅니다. `Esc`·오른쪽 클릭은 취소, `Enter`는 그 화면 전체 |
| **⌃⌥F** (Control+Option+F) | 마우스가 있는 화면 **전체**를 읽습니다. 한 번 더 누르면 직전 영역으로 돌아갑니다 |
| **⌃⌥P** (Control+Option+P) | **일시정지** / 다시 읽기. 화면 읽기와 번역 요청이 멈춥니다 |

- 바꾸려면 `config.json`에 `"hotkeys": {"region": "ctrl+alt+r", "full": "ctrl+alt+f", "pause": "ctrl+alt+p"}` 형식으로 적고 앱을 다시 시작합니다 (보조키: `ctrl` `alt` `shift` `cmd`, 키: 영문자·숫자).
- 다른 앱이 이미 같은 조합을 쓰고 있으면 등록에 실패하고, 상세 창의 **영역 선택** 버튼에 마우스를 올리면 이유가 보입니다.
- 같은 동작을 스크립트(단축어·Raycast 등)에서 부를 수도 있습니다: `curl -X POST -d '{"name":"region"}' http://127.0.0.1:8765/api/action` (`full`, `pause`도 가능).

## 화면 보는 법

| 표시 | 의미 |
|---|---|
| 노란 배경 + 굵은 히라가나 | 소리로는 아는 단어인데 한자로 쓰여 있음 — 이 앱의 핵심 |
| 빨간 밑줄 | 처음 보는 한자 단어 |
| 회색 밑줄 묶음 | 활용 덩어리 (`食べられなかった` = 食べる + られる + ない + た) |

- 단어 클릭 → 원형, 품사, 활용형, 활용 사슬, 한자별 한국 훈음(`簡` 대쪽 간)과 기억 요령.
- 각 단어를 **모름 / 소리로는 앎 / 한자로도 앎**으로 표시하면 `vocab.json`에 저장됩니다. "한자로도 앎"이 된 단어는 히라가나가 사라집니다 (모드 변경 가능).
- **자동 번역**을 끄면 Claude는 **지금 분석**을 누를 때만 호출됩니다. OCR·형태소 분석·히라가나는 항상 무료로 동작합니다.

## 번역 엔진

오버레이의 `번역:` 버튼(Apple → Google → Azure → DeepL → Claude 순서, 키를 저장한 엔진만) 또는 상세 창의 **번역 엔진**에서 고릅니다.

| 엔진 | 요금 | 한도 표시 / 자동 전환 |
|---|---|---|
| Apple | 무료 · 오프라인 | — |
| Google Cloud Translation | 월 50만 자 무료, 이후 100만 자당 $20 | 이번 달 사용 글자 수 / **499,000자**. "499,000자에 닿으면 Apple로 전환"이 켜져 있으면(기본) 보내기 전에 이번 요청까지 더해 확인하므로 무료 50만 자를 넘지 않음 |
| Microsoft Azure Translator | 무료(F0) 등급 월 200만 자. 유료(S1)는 100만 자당 $10 | 이번 달 사용 글자 수 / **1,999,000자**. Google과 같은 방식으로 멈춤 |
| DeepL API | Free 플랜 월 50만 자. Pro는 월 기본료 + 글자당 요금 | 이번 달 사용 글자 수 / **499,000자**. Free 키(`:fx`로 끝남)는 자동으로 무료 주소로 보냄 |
| Claude | 토큰 사용량만큼 | 이번 달 예상 비용 / 월 예산 (기본 $5). 예산에 닿으면 Claude 번역과 **Claude 설명**을 멈추고 Apple로 전환 |

- 키는 상세 창에 입력하면 `~/Library/Application Support/TranslateMonitor/secrets.json`(본인만 읽기)에 저장됩니다. 환경변수도 됩니다: `GOOGLE_TRANSLATE_API_KEY`, `AZURE_TRANSLATOR_KEY`, `AZURE_TRANSLATOR_REGION`, `DEEPL_API_KEY`.
- Azure는 키와 함께 리소스의 **지역**(예: `koreacentral`)을 넣어야 합니다. 전역(Global) 리소스면 비워 둡니다.
- Azure F0와 DeepL Free는 한도를 넘으면 서비스가 요청을 거절하므로 요금이 나오지 않습니다. 이 앱은 그 전에 Apple로 넘어갑니다.
- 사용량(`usage.json`)은 **이 앱이 보낸 요청만** 셉니다. 같은 Google·Anthropic 계정을 다른 곳에서도 쓰면 실제 청구액은 더 많을 수 있습니다.
- 키가 없거나, 한도에 닿거나, 오류가 나면 그 화면은 Apple로 번역하고 이유를 오버레이에 표시합니다.

## 설정 (환경변수)

| 변수 | 기본값 | 설명 |
|---|---|---|
| `TM_MODEL` | `claude-opus-5-5` | 비용을 줄이려면 `claude-haiku-5-5` |
| `TM_EFFORT` | `low` | 분석 깊이 (`low`/`medium`/`high`) |
| `TM_PORT` | `8765` | 웹 화면 포트 |

같은 텍스트는 캐시되어 다시 호출하지 않습니다. 거절(refusal) 시 서버 측 fallback 모델로 자동 재시도하도록 설정되어 있습니다.

## 파일

- `desktop.py` — 네이티브 앱: 오버레이 + 상세 창 + 영역 선택 레이어 (pywebview)
- `hotkeys.py` — 전역 단축키 (Carbon RegisterEventHotKey)
- `static/select.html` — 드래그로 영역 고르는 화면
- `build_app.sh` — `.app` 번들 생성
- `app.py` — 감시 루프 + 로컬 웹 서버
- `screen.py` — 캡처, 변화 감지, Vision OCR
- `morph.py` — 형태소 분석, 활용 덩어리, 히라가나 정렬
- `llm.py` — Claude 번역/설명 (구조화 출력)
- `vocab.py` — 내 단어장 (`vocab.json`)
- `static/overlay.html` — 오버레이
- `static/index.html` — 상세 창
- `dictionary.py` / `build_dicts.py` — 오프라인 사전 (`data/dict.sqlite`)
- `translate_local.py` / `translator/main.swift` — Apple 기기 내 번역 도우미

## 사전 라이선스

KANJIDIC2와 JMdict는 [EDRDG](https://www.edrdg.org/)의 자료로 CC BY-SA 4.0 라이선스를 따릅니다. JMdict JSON은 [jmdict-simplified](https://github.com/scriptin/jmdict-simplified)를 사용합니다.
