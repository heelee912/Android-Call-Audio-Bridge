import unittest
from unittest.mock import patch
import duet
import phone_audio as call


class AudioTest(unittest.TestCase):
    def test_windows_control_bytes(self):
        data = bytes(range(256)) * 5
        wire = call.pack(data)
        self.assertNotIn(b'\x1a', wire)
        self.assertEqual(call.unpack(wire.replace(b'\n', b'\r\n')), data)

    def test_partial_frame(self):
        with self.assertRaises(ValueError):
            call.unpack(b'AAAA')
        with self.assertRaises(ValueError):
            call.pack(b'')

    def test_phone_states(self):
        for a, f, b, expected in [(0,0,0,'idle'), (2,1,0,'active'), (1,0,0,'unsafe'),
                                  (2,3,0,'unsafe'), (2,1,1,'unsafe')]:
            raw = f'mCallState={a}\nmForegroundCallState={f}\nmBackgroundCallState={b}'
            with patch.object(call, 'adb', return_value=raw.encode()):
                self.assertEqual(call.state('test'), expected)

    def test_same_device(self):
        with patch.object(duet,'adb',return_value=b'one'), patch.object(duet,'deploy') as push, \
                patch('sys.argv',['duet.py','a','b']), patch('sys.stderr'):
            with self.assertRaises(SystemExit):
                duet.main()
            push.assert_not_called()
