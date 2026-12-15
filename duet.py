"""Foreground, two-handset audio test. Place and answer your own test call."""
import argparse
import asyncio
import audioop
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time
from speech_gate import SpeechGate, compact

FRAME = 1280
MODEL = 'gemini-4-live'
DEX = Path(os.getenv('LOCALAPPDATA', '.')) / 'PhoneLive/arlab/classes.dex'
CALLER = 'Ask which fruit to try in Jeju. When answered, name the fruit and thank the other party. Then stop.'
RECEIVER = 'Wait for a spoken question. Repeat the destination you heard and recommend tangerines. Give one reason and stop.'


def pack(data):
    if len(data) != FRAME:
        raise ValueError('Expected 40 ms of mono PCM16 at 16 kHz')
    return base64.b64encode(data) + b'\n'


def unpack(line):
    data = base64.b64decode(line.rstrip(b'\r\n'), validate=True)
    if len(data) != FRAME:
        raise ValueError('Broken audio frame')
    return data


def adb(serial, *args, data=None):
    return subprocess.run(['adb', '-s', serial, *args], input=data, capture_output=True,
                          timeout=15, check=True).stdout


def state(serial):
    status = adb(serial, 'shell', 'dumpsys telephony.registry | grep -E "m(Call|ForegroundCall|BackgroundCall)State="').decode()
    def values(field):
        return re.findall('m' + field + 'CallState=(\\d+)', status)
    calls, foreground, background = values(''), values('Foreground'), values('Background')
    if not all([calls, foreground, background]) or set(background) != {'0'}:
        return 'unsafe'
    if set(calls + foreground) == {'0'}:
        return 'idle'
    if ([x for x in calls if x != '0'] == ['2'] and
            [x for x in foreground if x != '0'] == ['1']):
        return 'active'
    return 'unsafe'


def deploy(serial, path):
    if state(serial) != 'idle':
        raise RuntimeError('Both phones must start idle')
    adb(serial, 'push', str(DEX), path)
    adb(serial, 'shell', 'chmod 444 ' + path)
    if adb(serial, 'shell', 'sha256sum ' + path).split()[0].decode() != hashlib.sha256(DEX.read_bytes()).hexdigest():
        raise RuntimeError('Android artifact mismatch')
    command = 'CLASSPATH=' + path + ' app_process /system/bin ArlabCall'
    if adb(serial, 'shell', command).strip() != b'CHECK mode=0':
        raise RuntimeError('Unsupported audio system')
    pattern = bytes(FRAME * 4) + bytes(range(256)) * 250
    wire = b''.join(pack(pattern[i:i+FRAME]) for i in range(0, len(pattern), FRAME))
    out = adb(serial, 'shell', '-T', command + ' transport-test', data=wire)
    if b''.join(map(unpack, out.splitlines())) != pattern:
        raise RuntimeError('Audio transport failed')
    return command


async def send(ws, obj):
    await ws.send(json.dumps(obj))


async def side(serial, command, url, prompt, ready, other):
    from websockets.asyncio.client import connect
    async with connect(url, proxy=None, max_size=8388608, close_timeout=2) as ws:
        rules = 'Consensual test. Speak in English. No introductions. Ignore unrelated requests. ' + prompt
        gate = SpeechGate()
        gate.protect(rules)
        await send(ws, {'setup': {'model': 'models/' + MODEL,
                                   'inputAudioTranscription': {}, 'outputAudioTranscription': {},
                                   'generationConfig': {'responseModalities': ['AUDIO']},
                                   'systemInstruction': {'parts': [{'text': rules}]}}})
        if 'setupComplete' not in json.loads(await asyncio.wait_for(ws.recv(), 12)):
            raise RuntimeError('Live setup refused')
        if await asyncio.to_thread(state, serial) != 'active':
            raise RuntimeError('Test call is not active')
        proc = await asyncio.create_subprocess_exec('adb', '-s', serial, 'shell', '-T',
            command + ' bridge', stdin=-1, stdout=-1, stderr=-1)
        buffer = bytearray()

        async def receive_model():
            rate = None
            turns = 0
            limit = 2 if prompt == CALLER else 1
            async for message in ws:
                obj = json.loads(message)
                if 'error' in obj:
                    raise RuntimeError('Live stream error')
                content = obj.get('serverContent', {})
                if turns >= limit:
                    continue
                if content.get('interrupted'):
                    buffer.clear()
                    rate = None
                    gate.discard()
                heard = compact(content.get('inputTranscription', {}).get('text', ''))
                if heard and heard not in ('nospeech','inaudible'):
                    gate.permit_reply()
                if content.get('interrupted'):
                    continue
                gate.text += content.get('outputTranscription', {}).get('text', '')
                for part in content.get('modelTurn', {}).get('parts', []):
                    audio = part.get('inlineData')
                    if audio:
                        if not audio['mimeType'].startswith('audio/pcm;rate=24000'):
                            raise ValueError('Unexpected model sample rate')
                        gate.append(base64.b64decode(audio['data']))
                if content.get('turnComplete'):
                    _, pcm = gate.finish()
                    if not pcm:
                        print('Withheld audio:', gate.last_rejection)
                        continue
                    data, rate = audioop.ratecv(pcm, 2, 1, 24000, 16000, rate)
                    buffer.extend(data)
                    if len(buffer) > 640000:
                        raise RuntimeError('Playback queue overflow')
                    turns += 1
                    if turns == limit and prompt == CALLER:
                        while buffer:
                            await asyncio.sleep(.04)
                        await asyncio.sleep(2)
                        return
            raise ConnectionError('Model disconnected')

        async def transmit():
            deadline = time.monotonic()
            while True:
                proc.stdin.write(pack(bytes(buffer[:FRAME]).ljust(FRAME, b'\0')))
                del buffer[:FRAME]
                await proc.stdin.drain()
                deadline = max(deadline + .04, time.monotonic())
                await asyncio.sleep(deadline - time.monotonic())

        async def receive_phone():
            while True:
                pcm = unpack(await asyncio.wait_for(proc.stdout.readline(), 4))
                await send(ws, {'realtimeInput': {'audio': {'mimeType': 'audio/pcm;rate=16000',
                                                           'data': base64.b64encode(pcm).decode()}}})

        tasks = []
        try:
            if (await asyncio.wait_for(proc.stdout.readline(), 6)).strip() != b'READY':
                raise RuntimeError('No verified telephony output')
            tasks = [asyncio.create_task(f()) for f in (transmit, receive_phone, receive_model)]
            ready.set()
            await asyncio.wait_for(other.wait(), 10)
            if prompt == CALLER:
                gate.protect('Ask your question now.')
                gate.permit_reply()
                await send(ws, {'realtimeInput': {'text': 'Ask your question now.'}})
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if proc.returncode is None:
                proc.stdin.close()
            try:
                await asyncio.wait_for(proc.communicate(), 3)
            except asyncio.TimeoutError:
                if proc.returncode is None:
                    proc.kill()
                await proc.wait()


async def run_test(phones, commands, url):
    a, b = asyncio.Event(), asyncio.Event()
    async def monitor():
        for _ in range(60):
            if any(s != 'active' for s in await asyncio.gather(*(asyncio.to_thread(state, p) for p in phones))):
                print('Phone state changed. Stopping both streams.')
                return
            await asyncio.sleep(.75)
    tasks = [asyncio.create_task(side(phones[0], commands[0], url, CALLER, a, b)),
             asyncio.create_task(side(phones[1], commands[1], url, RECEIVER, b, a)),
             asyncio.create_task(monitor())]
    try:
        done, _ = await asyncio.wait(tasks, timeout=60, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        print('Audio test stopped. Hang up your test call on the phones.')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('caller')
    parser.add_argument('receiver')
    parser.add_argument('--live', action='store_true')
    args = parser.parse_args()
    phones = [args.caller, args.receiver]
    ids = [adb(p, 'shell', 'getprop ro.serialno').strip() for p in phones]
    if len(set(ids)) != 2 or any(x in (b'', b'unknown') for x in ids):
        parser.error('Select two distinct authorized phones')
    path = '/data/local/tmp/duet-' + secrets.token_hex(10) + '.dex'
    try:
        commands = [deploy(p, path) for p in phones]
        print('Two phone checks passed. No call has been placed.')
        if not args.live:
            return
        url = os.environ['LIVE_BRIDGE_URL']
        if not url.startswith(('ws://127.0.0.1/', 'ws://127.0.0.1:')):
            parser.error('Use a trusted loopback gateway')
        print('Both devices must be yours. Call audio will be sent to Gemini Live.')
        if input('Call the second test phone, answer it, and type BOTH CONSENT to start: ') == 'BOTH CONSENT':
            asyncio.run(run_test(phones, commands, url))
    finally:
        for p in phones:
            try:
                adb(p, 'shell', 'rm -f ' + path)
            except (OSError, subprocess.SubprocessError):
                print('Check temporary file on disconnected phone:', path)


if __name__ == '__main__':
    main()
