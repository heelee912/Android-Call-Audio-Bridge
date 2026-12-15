# Android Call Audio Bridge

**Android 휴대전화의 실제 이동통신 통화에 Gemini Live 음성을 연결하는 Windows 예제입니다.** 상대방의 목소리를 듣고 생성한 답변을 휴대전화의 통화 송신 장치로 보냅니다. PC 마이크, 스피커, Bluetooth 헤드셋, Windows 휴대폰과 연결 앱이 필요 없습니다.

[How it works](#how-it-works) · [Requirements](#before-you-run-it) · [Run on Windows](#run-on-windows) · [Verification](#verification-scope)

## 상대방에게 소리가 가는 경로

아래 그림은 휴대전화 한 대를 기준으로 합니다. 공개 예제는 이 구성을 두 대에서 각각 실행합니다.

```mermaid
flowchart LR
    subgraph Phone[Android]
        RX[통화 수신음 · Downlink]
        TX[통화 송신 장치 · Telephony TX]
    end
    subgraph Host[Windows PC]
        IN[duet.py · 수신]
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
| Windows PC · [duet.py](duet.py) | 휴대전화마다 별도 연결을 열고, 음성 조각을 조립하고 검사한 뒤 통화 형식으로 변환합니다. 두 모델 사이에 음성을 직접 복사하지 않습니다. |
| 로컬 A2A · AIStudio2API | Gemini Live 양방향 WebSocket을 연결합니다. 같은 규격을 구현한 로컬 게이트웨이도 가능합니다. 이 저장소에는 게이트웨이나 계정이 포함되지 않습니다. |
| 클라우드 · Gemini Live | 음성을 듣고 다음 답변을 음성으로 생성합니다. 입력과 출력의 전사도 같은 세션에서 받습니다. 모델 추론은 클라우드에서 이루어집니다. |

### 왜 통화 송신 장치를 직접 선택하나요?

휴대전화 수화기에서 목소리가 들려도 통화 상대가 들었다는 뜻은 아닙니다. 시험 기기에서는 기본 통화 출력이 수화기로 연결된 적이 있었습니다. [Android 코드](ArlabCall.java)의 `relay()`는 다음 순서로 실제 경로를 확인합니다.

1. 통화 상태와 기기의 통화 오디오 지원 여부를 확인합니다. 수신음은 `getCallDownlinkExtractionAudioRecord()`로 읽습니다.
2. Android 출력 장치 중 `TYPE_TELEPHONY`이며 `isSink()`인 장치를 찾습니다. 이것이 상대방에게 소리를 보내는 **Telephony TX**입니다.
3. 음성 통신용 `AudioTrack`에 `setPreferredDevice(tx)`를 적용하고 무음을 먼저 보냅니다. `getRoutedDevice()`의 실제 장치 ID가 선택한 TX와 일치해야 `READY`를 반환합니다. 실패하면 중단합니다.
4. 최종 확인은 반대편 휴대전화에서 합니다. 발신 측 질문에 수신 측이 답하고, 발신 측이 답변에서 들은 항목을 다시 말하는지 확인합니다.

### Gemini Live 한 세션으로 처리하는 이유

한쪽에 한 세션이면 듣기와 말하기가 모두 가능합니다. 별도의 음성 인식 모델, 텍스트 답변 모델, 음성 합성 모델을 차례로 호출하지 않습니다. 두 기기 시험에는 독립된 세션 두 개가 쓰입니다. 이 예제에서 사용한 모델 ID는 `gemini-4-live`입니다. 모델이 자동으로 최신 버전으로 바뀌지는 않습니다.

[발화 검사 코드](speech_gate.py)는 매번 발화가 끝나면 같은 Live 세션이 보낸 출력 전사를 검사합니다. 지시문이 섞이거나 전사가 없거나 요청 없이 생성된 발화는 통째로 버립니다. 발화 도중 중단되면 보관한 음성도 비웁니다. 이 검사는 발화 횟수와 독립적입니다. 공개 예제의 질문·답변·감사 인사 횟수 제한은 시험을 끝내기 위한 장치입니다.

**절충점** — 첫 음성이 나오기까지 한 발화의 생성 시간이 추가됩니다. 전사 오류나 의역은 놓칠 수 있고 정상 문장을 차단할 수도 있습니다. 민감한 정보는 지시문에 넣지 마십시오. 통화 음성은 PC를 거쳐 외부 모델로 전송됩니다.

## How it works

The Android worker extracts the remote party’s downlink and injects the reply into **Telephony TX**. It selects an output sink of type `TYPE_TELEPHONY` before playback, writes silence and checks the actual route ID before reporting ready. Hearing audio locally is insufficient evidence of delivery. Check the opposite handset.

Windows runs two independent clients. The only path between the two conversations is the cellular call. Authorized ADB carries signed 16-bit mono PCM at 16 kHz in 40 ms frames (1,280 bytes each). Base64 framing preserves arbitrary bytes, including line breaks and Ctrl+Z. A local gateway such as AIStudio2API forwards bidirectional audio to cloud Gemini Live. Each session supplies speech and transcripts without a separate speech recognizer or synthesizer.

The PC holds 24 kHz output until turn completion, checks the transcript and resamples accepted replies to 16 kHz. Missing transcripts, unsolicited replies and detected instruction echoes are withheld. This adds latency and can miss paraphrases or transcription errors. The demo also bounds the exchange to one question, one answer and a closing acknowledgement.

## Before you run it

- Use only two dedicated test handsets you control, with everyone’s informed consent. Do not use with emergency services, third parties, sensitive calls, or unattended devices. Carrier and model charges may apply.
- The live test sends call audio through your trusted local WebSocket gateway to Gemini. The demo does not write audio or transcripts to disk. Your dialer, gateway and provider can have their own retention settings.
- This requires a device build that already permits Android shell call audio, including call redirection and a telephony output. Android system APIs are version-dependent. A successful idle check cannot guarantee working in-call routing.
- The public sample leaves dialing, answering and hanging up to the operator. It does not include ARLab, accounts, credentials or a model gateway.

## Run on Windows

Use Python 3.10–3.12, JDK 17 or 21, Android SDK Platform 35, Build Tools 36.0.0, and platform-tools on PATH. Set ANDROID_HOME if the SDK is outside the default Windows location.

```powershell
python -m pip install "websockets>=15,<17"
./build-arlab-voice.ps1
python -m unittest discover
adb devices
python duet.py CALLER_SERIAL RECEIVER_SERIAL
```

Replace both serials with distinct entries from adb devices. Start with both phones idle. This first command checks the audio system and round-trips 69,120 synthetic bytes per device. It never places a call.

For the optional live test, set LIVE_BRIDGE_URL to a trusted loopback WebSocket endpoint implementing Gemini BidiGenerateContent with model gemini-4-live. Run the following command **before** placing the call.

```powershell
# Example for a compatible local AIStudio2API configuration. Adjust the port if needed.
$env:LIVE_BRIDGE_URL = 'ws://127.0.0.1:2048/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent'
python duet.py CALLER_SERIAL RECEIVER_SERIAL --live
```

Wait for the consent prompt. Connect the two test phones manually, then confirm at the console. The caller asks for fruit advice and the receiver answers. Listen to the opposite phones to verify delivery. Hang up both phones after the exchange. Ctrl+C stops the bridge. The host ends streaming after at most 60 seconds and the device worker also has a watchdog.

## Verification scope

The Android worker was tested over a cellular call between two Samsung Galaxy Quantum devices using an independent private ARLab controller. The standalone public controller has separate idle checks and tests. Verify it on your own devices before relying on it. The controller checks Android phone state periodically. Do not allow other calls during a test.
