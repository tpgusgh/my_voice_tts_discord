# myvoicetts

내 목소리로 읽어주는 디스코드 TTS 봇. 지정한 텍스트 채널의 모든 메시지를, 작성자가 들어가있는 보이스 채널에서 본인 목소리로 합성·재생합니다.

## 구성

- **TTS 엔진**: [Coqui XTTS v2](https://github.com/idiap/coqui-ai-TTS) (오픈소스, 음성 복제, 한국어 지원)
- **Discord**: discord.py 2.x
- **참조 음성**: `voice.wav` (변환된 본인 목소리, 6초 이상이면 충분)

## 요구 사항

- macOS (Apple Silicon 권장 / MPS 가속)
- Python 3.11
- ffmpeg (`brew install ffmpeg`)
- Discord 봇 토큰 + **Message Content Intent** 활성화

## 설치

```bash
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

첫 실행 시 XTTS 모델 약 1.87GB가 자동 다운로드됩니다.

## 설정

1. **음성 샘플 준비**: 본인 목소리 30초~1분 녹음을 `voice.m4a` (또는 `voice.wav`)로 저장
2. m4a면 변환:
   ```bash
   ffmpeg -y -i voice.m4a -ac 1 -ar 22050 voice.wav
   ```
3. **`.env`** 파일 생성:
   ```
   DISCORD_TOKEN=발급받은_봇_토큰
   TTS_LANGUAGE=ko
   ```

## Discord 봇 셋업

1. https://discord.com/developers/applications 에서 애플리케이션 생성 → Bot 추가
2. **Bot 탭**에서 `MESSAGE CONTENT INTENT` 토글 ON
3. **OAuth2 → URL Generator**:
   - Scopes: `bot`, `applications.commands`
   - Bot Permissions: `Send Messages`, `Connect`, `Speak`, `Use Slash Commands`
4. 생성된 URL로 서버에 초대

## 실행

```bash
./run.sh
```

또는

```bash
source venv/bin/activate
python bot.py
```

## 사용법

| 명령어 | 설명 |
|--------|------|
| `/설정` | 현재 텍스트 채널을 TTS 채널로 지정 (채널 관리 권한 필요) |
| `/해제` | TTS 채널 지정 해제 |
| `/나가기` | 봇이 보이스 채널에서 퇴장 |

1. 보이스 채널 입장
2. 지정된 텍스트 채널에 메시지 입력
3. 봇이 자동으로 보이스 채널에 들어와서 본인 목소리로 메시지를 읽음

## 텍스트 처리

- URL → "링크"로 치환
- 멘션, 커스텀 이모지, 유니코드 이모지 제거
- 숫자 → 한글로 변환 ("100" → "백")
- 한 메시지 최대 300자, 문장(`.!?` 등) 단위로 자동 분할 후 파이프라인 합성

## 파라미터 튜닝 ([bot.py](bot.py))

| 변수 | 기본값 | 설명 |
|------|--------|------|
| `speed` | 1.15 | 발화 속도 |
| `temperature` | 0.65 | 낮을수록 안정적, 높을수록 표현력↑ |
| `repetition_penalty` | 10.0 | 반복·환각 억제 |

## 주의

- `.env`(토큰)와 `config.json`(서버별 채널 설정)은 `.gitignore`에 포함되어 있습니다.
- 첫 합성은 모델 워밍업 때문에 수십 초 걸리지만 이후엔 짧은 문장 기준 5~15초.
- 학교/회사 등에서 `discord.com` 도메인이 차단된 네트워크에서는 봇이 로그인하지 못합니다.
