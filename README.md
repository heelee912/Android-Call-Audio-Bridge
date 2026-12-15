# Android Call Audio Bridge

**A2A(AIStudio2API)로 서비스하는 Gemini Live를 Android의 실제 전화 회선에 연결합니다.** 휴대전화 한 대와 Windows PC에서 실행합니다. 상대방은 평소처럼 전화로 대화하면 됩니다. 상대방 기기에는 앱 설치가 필요 없습니다.

- [phone_audio.py](phone_audio.py) — 모델과 독립적으로 통화 수신음을 읽고 답변 음성을 송신하는 모듈
- [call.py](call.py) — A2A에 연결해 실제 대화를 진행하는 실행 프로그램
- [ArlabCall.java](ArlabCall.java) — Android에서 통화 장치를 선택하고 음성을 주고받는 코드
- [duet.py](duet.py) — 두 기기 사이의 전달을 검증할 때만 쓰는 예제

[한 대로 실행](#one-phone) · [모델 연결 방법](#integration) · [English](#how-it-works)

## 상대방에게 소리가 가는 경로

PC는 음성 형식 변환과 전송을, Gemini Live는 대화를 담당합니다. PC 마이크, 스피커, Bluetooth 헤드셋, Windows 휴대폰과 연결 앱은 필요 없습니다.

```mermaid
flowchart LR
    subgraph Phone[Android]
        RX[통화 수신음 · Downlink]
        TX[통화 송신 장치 · Telephony TX]
    end
    subgraph Host[Windows PC]
        IN[phone_audio.py · 수신]
        GW[AIStudio2API · 로컬 연결]
        OUT[발화 검사 및 변환]
    end
    Peer[통화 상대] -->|이동통신망| RX
    RX -->|ADB 16 kHz| IN --> GW
    GW -->|음성| Live[Gemini Live · 클라우드]
    Live -->|24 kHz 음성 및 전사| GW
    GW --> OUT -->|ADB 16 kHz| TX
    TX -->|이동통신망| Peer
```

| 위치 | 실제 역할 |
| --- | --- |
| Android · [ArlabCall.java](ArlabCall.java) | 통화 중 상대방 소리를 추출하고, 답변을 이동통신망으로 보내는 출력 장치를 선택합니다. |
| Windows PC · [call.py](call.py) | 한 회선에 Live 연결 하나를 열고, 음성 조각을 조립하고 검사한 뒤 통화 형식으로 변환합니다. |
| 로컬 A2A · AIStudio2API | Gemini Live 양방향 WebSocket을 연결합니다. 같은 규격을 구현한 로컬 게이트웨이도 가능합니다. 이 저장소에는 게이트웨이나 계정이 포함되지 않습니다. |
| 클라우드 · Gemini Live | 음성을 듣고 다음 답변을 음성으로 생성합니다. 입력과 출력의 전사도 같은 세션에서 받습니다. 모델 추론은 클라우드에서 이루어집니다. |

### 왜 통화 송신 장치를 직접 선택하나요?

휴대전화 수화기에서 목소리가 들려도 통화 상대가 들었다는 뜻은 아닙니다. 시험 기기에서는 기본 통화 출력이 수화기로 연결된 적이 있었습니다. [Android 코드](ArlabCall.java)의 `relay()`는 다음 순서로 실제 경로를 확인합니다.

1. 통화 상태와 기기의 통화 오디오 지원 여부를 확인합니다. 수신음은 `getCallDownlinkExtractionAudioRecord()`로 읽습니다.
2. Android 출력 장치 중 `TYPE_TELEPHONY`이며 `isSink()`인 장치를 찾습니다. 이것이 상대방에게 소리를 보내는 **Telephony TX**입니다.
3. 음성 통신용 `AudioTrack`에 `setPreferredDevice(tx)`를 적용하고 무음을 먼저 보냅니다. `getRoutedDevice()`의 실제 장치 ID가 선택한 TX와 일치해야 `READY`를 반환합니다. 실패하면 중단합니다.
4. 최종 확인은 반대편 휴대전화에서 합니다. 상대방의 질문이 모델에 도착하고 상대방이 모델의 답변을 들었는지 양쪽에서 확인합니다.

### Gemini Live 한 세션으로 처리하는 이유

한쪽에 한 세션이면 듣기와 말하기가 모두 가능합니다. 별도의 음성 인식 모델, 텍스트 답변 모델, 음성 합성 모델을 차례로 호출하지 않습니다. 두 기기 시험에는 독립된 세션 두 개가 쓰입니다. 이 예제에서 사용한 모델 ID는 `gemini-4-live`입니다. 모델이 자동으로 최신 버전으로 바뀌지는 않습니다.

[발화 검사 코드](speech_gate.py)는 매번 발화가 끝나면 같은 Live 세션이 보낸 출력 전사를 검사합니다. 지시문이 섞이거나 전사가 없거나 요청 없이 생성된 발화는 통째로 버립니다. 발화 도중 중단되면 보관한 음성도 비웁니다. 이 검사는 발화 횟수와 독립적입니다. 질문·답변·감사 인사 횟수 제한은 duet.py에만 적용됩니다.

**절충점** — 첫 음성이 나오기까지 한 발화의 생성 시간이 추가됩니다. 전사 오류나 의역은 놓칠 수 있고 정상 문장을 차단할 수도 있습니다. 민감한 정보는 지시문에 넣지 마십시오. 통화 음성은 PC를 거쳐 외부 모델로 전송됩니다.

## One phone

### 휴대전화 한 대로 사용하기

통화 오디오 접근을 이미 허용하는 Android 빌드와 승인된 ADB 연결이 필요합니다. 일반 Android 앱 권한만으로는 동작을 보장할 수 없습니다. A2A는 별도로 실행해 두고 Live 양방향 연결을 지원하는지 확인하세요. 모든 참가자가 AI 참여와 클라우드 음성 처리에 동의한 통화에서만 사용하세요.

Windows 준비물은 Python 3.10–3.12, JDK 17 또는 21, Android SDK Platform 35, Build Tools 36.0.0, PATH에 등록된 adb입니다. SDK를 다른 위치에 설치했다면 ANDROID_HOME을 지정하세요.

```powershell
python -m pip install "websockets>=15,<17"
./build-arlab-voice.ps1
adb devices
python call.py PHONE_SERIAL --check
python call.py PHONE_SERIAL --brief brief.example.txt
```

1. PHONE_SERIAL을 adb devices에서 확인한 기기 값으로 바꿉니다. 공개 저장소의 빌드 경로가 바뀌었으므로 이전 사용자는 위 빌드를 다시 실행하세요.
2. [brief.example.txt](brief.example.txt)에 목적과 공개 가능한 사실을 작성하세요. 파일 전체가 모델로 전송됩니다.
3. 통화 전 대기 상태에서 실행합니다. 프로그램이 준비되면 휴대전화에서 직접 전화를 걸거나 받습니다. 상대방 동의를 확인하고 콘솔에 `CONSENT`를 입력하세요.
4. 기본값은 모델이 먼저 말합니다. 상대방이 먼저 말하는 경우 `--listen-first`를 붙이세요. 모델 변경은 `--model`, 승인된 답변 전사 표시는 `--show-text`를 사용합니다.
5. 통화를 끊으면 전송도 멈춥니다. Ctrl+C는 AI 연결만 종료하므로 전화가 연결되어 있다면 휴대전화에서 종료하세요. 회선 상태가 불명확하거나 연결이 끊기면 자동 재발신하지 않습니다.

기본 주소는 아래와 같습니다. 로컬 A2A 설정이 다른 경우에만 변경합니다.

```powershell
$env:LIVE_BRIDGE_URL = 'ws://127.0.0.1:2048/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent'
```

## Integration

### 이미 모델을 서비스 중이라면

호출하는 프로그램이 이미 음성 모델에 연결되어 있으면 [phone_audio.py](phone_audio.py)의 두 방향만 연결하면 됩니다. 아래는 기존 모델의 음성 입출력 함수를 인자로 받는 예시입니다. A2A용 완성 구현은 [call.py](call.py)의 `stream()`입니다.

```python
import asyncio
from phone_audio import prepare, CallAudio

async def attach(serial, send_to_model, approved_replies):
    with prepare(serial) as command:  # run while idle
        if input("Connect the call and type CONSENT after everyone agrees: ") != "CONSENT":
            return
        phone = CallAudio(serial, command)

        async def receive_model():
            async for pcm in approved_replies:
                if pcm is None:        # interruption
                    phone.clear()
                else:
                    phone.play(pcm, rate=24000)

        await phone.run(send_to_model, receive_model)
```

- **휴대전화 → 모델** — `send_to_model(pcm)`은 40ms마다 16kHz 모노 PCM16 1,280바이트를 받는 비동기 함수입니다. A2A에서는 Base64로 변환해 `realtimeInput.audio.data`에 넣습니다.
- **모델 → 휴대전화** — `serverContent.modelTurn.parts[].inlineData.data`에서 Base64를 풀어 24kHz PCM을 얻습니다. `call.py`는 출력 전사 검사 후 `phone.play()`에 전달합니다. 모듈이 16kHz로 변환하고 40ms 단위로 나눠 Android에 보냅니다. WAV 헤더나 압축 음성을 그대로 넣지 마세요.
- `approved_replies`는 송출해도 되는 음성을 제공하는 비동기 반복자입니다. 직접 연결할 때는 호출 측에서 발화 검사를 맡습니다. 반복자가 끝나면 대기 중인 음성도 버리고 연결을 닫으므로 대화 중에는 계속 열어 두세요.
- 단일 통화에는 시험용 90초 제한이 없습니다. 통신이 3.5초 이상 끊기거나 송신 장치가 바뀌면 Android 작업자가 멈춥니다. 한 발화의 보관 한도는 20초입니다. 모델 서비스의 세션 제한은 별도로 적용됩니다.

## How it works

The Android worker extracts the remote party’s downlink and injects the reply into **Telephony TX**. It selects an output sink of type `TYPE_TELEPHONY` before playback, writes silence and checks the actual route ID before reporting ready. Hearing audio locally is insufficient evidence of delivery. Check the opposite handset.

Use one Android handset and one Live session. The remote party needs only an ordinary phone. Authorized ADB carries signed 16-bit mono PCM at 16 kHz in 40 ms frames (1,280 bytes each). Base64 framing preserves arbitrary bytes, including line breaks and Ctrl+Z. A local gateway such as AIStudio2API forwards bidirectional audio to cloud Gemini Live. Each session supplies speech and transcripts without a separate speech recognizer or synthesizer.

The PC holds 24 kHz output until turn completion, checks the transcript and resamples accepted replies to 16 kHz. Missing transcripts, unsolicited replies and detected instruction echoes are withheld. This adds latency and can miss paraphrases or transcription errors. Only the optional two-phone demo bounds the exchange to one question, one answer and a closing acknowledgement.

## Before you run it

- Use a handset you control with informed consent from everyone for AI participation and cloud audio processing. Avoid emergency services, sensitive calls and unattended use. Carrier and model charges may apply.
- The bridge sends call audio through your trusted local WebSocket gateway to Gemini. The bridge does not write audio or transcripts to disk. Your dialer, gateway and provider can have their own retention settings.
- This requires a device build that already permits Android shell call audio, including call redirection and a telephony output. Android system APIs are version-dependent. A successful idle check cannot guarantee working in-call routing.
- The public sample leaves dialing, answering and hanging up to the operator. It does not include ARLab, accounts, credentials or a model gateway.

## Run on Windows

Use Python 3.10–3.12, JDK 17 or 21, Android SDK Platform 35, Build Tools 36.0.0, and platform-tools on PATH. Set ANDROID_HOME if the SDK is outside the default Windows location.

```powershell
python -m pip install "websockets>=15,<17"
./build-arlab-voice.ps1
python -m unittest discover
adb devices
python call.py PHONE_SERIAL --check
python call.py PHONE_SERIAL --brief brief.example.txt
```

Replace PHONE_SERIAL with one authorized device. Start idle and edit the UTF-8 brief first. Start or answer the call manually, then enter CONSENT. The default gateway is AIStudio2API on loopback port 2048. Override LIVE_BRIDGE_URL for a different local endpoint. Use --model for a compatible Live model or --listen-first to wait for the remote party. Ctrl+C stops streaming only. Hang up on the handset.

### Optional two-phone test

Run `python duet.py CALLER_SERIAL RECEIVER_SERIAL --live` with two dedicated idle phones. Follow the consent prompt and connect them manually. Each has an independent model. Their only audio link is the cellular network. The host stops streaming within 60 seconds. Hang up both phones.

## Verification scope

The original Android routing was tested over a cellular call between two Samsung Galaxy Quantum devices with a private controller. The standalone single-phone release passed idle device checks and a 69,120-byte transport round trip. Separately, a simulated phone sent speech through the public Python adapter to a real AIStudio2API Gemini Live session and received non-silent phone frames. A live carrier call with this release remains unverified. Verify remote audibility on your own setup.
