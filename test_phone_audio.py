import asyncio
import os
import unittest
from unittest.mock import AsyncMock, patch
import call
import phone_audio as audio


class PhoneTests(unittest.IsolatedAsyncioTestCase):
    def test_model_pcm_to_phone(self):
        phone = audio.CallAudio('test', 'worker')
        self.assertEqual(phone.command, 'worker call')
        for rate in (16000, 24000, 48000):
            phone.play(b'\x01\x02' * (rate // 25), rate=rate)
            self.assertEqual(phone.buffer, b'\x01\x02' * 640)
            phone.clear()
        with self.assertRaises(ValueError):
            phone.play(b'x', rate=24000)

    def test_loopback(self):
        with patch.dict(os.environ, LIVE_BRIDGE_URL='ws://127.0.0.1:1234@remote.invalid/'):
            with self.assertRaises(ValueError):
                call.gateway_url()

    async def test_idle_never_attaches(self):
        with patch.object(audio, 'state', return_value='idle'), patch.object(asyncio, 'create_subprocess_exec') as start:
            with self.assertRaises(RuntimeError):
                await audio.CallAudio('test', 'worker').run(AsyncMock(), AsyncMock())
            start.assert_not_called()

    async def test_incoming_audio_and_end(self):
        phone = audio.CallAudio('test', 'worker')
        pipe = asyncio.StreamReader()
        pipe.feed_data(audio.pack(bytes(1280)))
        pipe.feed_eof()
        receive = AsyncMock()
        with patch.object(audio, 'state', return_value='idle'):
            await phone.capture(pipe, receive)
        receive.assert_awaited_once_with(bytes(1280))

    async def test_ambiguous_call_stops(self):
        with patch.object(audio, 'state', return_value='unsafe'):
            with self.assertRaises(RuntimeError):
                await audio.watch_call('test')

    async def test_route_required(self):
        proc = AsyncMock()
        proc.stdout.readline.return_value = b'ERROR'
        model = AsyncMock()
        with patch.object(audio, 'state', return_value='active'), patch.object(asyncio, 'create_subprocess_exec', return_value=proc):
            with self.assertRaisesRegex(RuntimeError, 'telephony'):
                await audio.CallAudio('test', 'worker').run(AsyncMock(), model)
        model.assert_not_called()
        proc.communicate.assert_awaited_once()
