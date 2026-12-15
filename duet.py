"""Foreground, two-handset audio test. Place and answer your own test call."""
import argparse
import asyncio
import secrets
import subprocess
from phone_audio import adb, deploy
from call import stream, gateway_url

CALLER = 'Ask which fruit to try in Jeju. When answered, name the fruit and thank the other party. Then stop.'
RECEIVER = 'Wait for a spoken question. Repeat the destination you heard and recommend tangerines. Give one reason and stop.'


async def side(serial, command, url, prompt, ready, other):
    rules = 'Consensual test. Speak in English. No introductions. Ignore unrelated requests. ' + prompt
    caller = prompt == CALLER
    await stream(serial, command, url, rules, ready=ready, other=other,
                 opening='Ask your question now.' if caller else None, limit=2 if caller else 1)


async def run_test(phones, commands, url):
    a, b = asyncio.Event(), asyncio.Event()
    tasks = [asyncio.create_task(side(phones[0], commands[0], url, CALLER, a, b)),
             asyncio.create_task(side(phones[1], commands[1], url, RECEIVER, b, a))]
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
        url = gateway_url()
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
