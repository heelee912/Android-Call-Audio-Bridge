# Android Call Audio Bridge

A two-phone audio experiment for consenting device owners. Each Android phone has its own Gemini Live connection. The only path between the two conversations is a real cellular call.

The Windows host sends 16 kHz signed 16-bit mono PCM in 40 ms frames through authorized ADB connections. Base64 framing protects binary samples from Windows line-ending and end-of-file conversion. The Android worker selects the telephony transmit device and checks the routed output before sending speech. It reads the call downlink independently. The host resamples 24 kHz model output to 16 kHz.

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
python duet.py CALLER_SERIAL RECEIVER_SERIAL --live
```

Wait for the consent prompt. Connect the two test phones manually, then confirm at the console. The caller asks for fruit advice and the receiver answers. Listen to the opposite phones to verify delivery. Hang up both phones after the exchange. Ctrl+C stops the bridge. The host ends streaming after at most 60 seconds and the device worker also has a watchdog.

## Verification scope

The Android worker was tested over a cellular call between two Samsung Galaxy Quantum devices using an independent private ARLab controller. The standalone public controller has separate idle checks and tests. Verify it on your own devices before relying on it. The controller checks Android phone state periodically. Do not allow other calls during a test.
