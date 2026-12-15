"""Bidirectional Android call audio, independent of the model or gateway."""
from contextlib import contextmanager
import asyncio
import audioop
import base64
import hashlib
import os
from pathlib import Path
import re
import secrets
import subprocess
import time


FRAME = 1280
DEX = Path(os.getenv('LOCALAPPDATA', '.')) / 'AndroidCallAudioBridge/classes.dex'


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
        raise RuntimeError('Start with the phone idle')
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


async def watch_call(serial):
    while True:
        current = await asyncio.to_thread(state, serial)
        if current == 'idle':
            return
        if current != 'active':
            raise RuntimeError('Ambiguous or multiple calls. Stopping audio.')
        await asyncio.sleep(.75)



@contextmanager
def prepare(serial):
    """Check and install once while idle. Remove the temporary worker on exit."""
    if not DEX.is_file():
        raise FileNotFoundError('Run build-arlab-voice.ps1 first')
    path = '/data/local/tmp/call-' + secrets.token_hex(10) + '.dex'
    try:
        yield deploy(serial, path)
    finally:
        try:
            adb(serial, 'shell', 'rm -f ' + path)
        except (OSError, subprocess.SubprocessError):
            print('Check temporary file on disconnected phone:', path)


class CallAudio:
    """One call. All callbacks and playback run on the same asyncio loop."""
    def __init__(self, serial, command, *, demo=False):
        self.serial = serial
        self.command = command + (' bridge' if demo else ' call')
        self.buffer = bytearray()
        self.started = False
        self.clear()

    @property
    def playing(self):
        return bool(self.buffer)

    def clear(self):
        self.buffer.clear()
        self.rate_state = None
        self.source_rate = None

    def play(self, pcm, *, rate):
        """Queue approved mono signed 16-bit little-endian PCM for Telephony TX."""
        if rate not in (16000, 24000, 48000) or len(pcm) % 2:
            raise ValueError('Invalid PCM rate or sample alignment')
        if self.source_rate != rate:
            self.rate_state = None
            self.source_rate = rate
        data, self.rate_state = audioop.ratecv(pcm, 2, 1, rate, 16000, self.rate_state)
        if len(self.buffer) + len(data) > 640000:
            raise RuntimeError('Playback queue overflow')
        self.buffer.extend(data)

    async def transmit(self, pipe):
        deadline = time.monotonic()
        while True:
            pipe.write(pack(bytes(self.buffer[:FRAME]).ljust(FRAME, b'\0')))
            del self.buffer[:FRAME]
            await pipe.drain()
            deadline = max(deadline + .04, time.monotonic())
            await asyncio.sleep(deadline - time.monotonic())

    async def capture(self, pipe, on_audio):
        while True:
            frame = await asyncio.wait_for(pipe.readline(), 4)
            if not frame and await asyncio.to_thread(state, self.serial) == 'idle':
                return
            await on_audio(unpack(frame))

    async def run(self, on_audio, receive_model):
        if self.started:
            raise RuntimeError('Create a fresh CallAudio for each call')
        self.started = True
        if await asyncio.to_thread(state, self.serial) != 'active':
            raise RuntimeError('No single active call')
        proc = await asyncio.create_subprocess_exec('adb', '-s', self.serial, 'shell', '-T',
            self.command, stdin=-1, stdout=-1, stderr=-1)
        tasks = []
        try:
            if (await asyncio.wait_for(proc.stdout.readline(), 6)).strip() != b'READY':
                raise RuntimeError('No verified telephony output')
            print('Telephony TX ready. Streaming.', flush=True)
            tasks = [asyncio.create_task(job) for job in (
                self.transmit(proc.stdin), self.capture(proc.stdout, on_audio),
                receive_model(), watch_call(self.serial))]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.clear()
            if proc.returncode is None:
                proc.stdin.close()
            try:
                await asyncio.wait_for(proc.communicate(), 3)
            except asyncio.TimeoutError:
                if proc.returncode is None:
                    proc.kill()
                await proc.wait()
