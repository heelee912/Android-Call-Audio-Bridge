import unittest
from speech_gate import SpeechGate


class SpeechGateTests(unittest.TestCase):
    def setUp(self):
        self.gate = SpeechGate()

    def utter(self, text, requested=True, pcm=b'\0'*2400):
        if requested:
            self.gate.permit_reply()
        self.gate.append(pcm)
        self.gate.text = text
        return self.gate.finish()[1]

    def test_no_turn_limit_or_unsolicited_followup(self):
        for _ in range(25):
            self.assertTrue(self.utter('감사합니다.'))
            self.assertFalse(self.utter('한 번 더요.', False))

    def test_missing_or_incomplete(self):
        for text in ('', '...', '<no speech>', '[silence]', '무음'):
            self.assertFalse(self.utter(text))
        self.assertFalse(self.utter('안녕', pcm=bytes(5*48000)))

    def test_embedded_directive(self):
        for text in ('요청하신 시험 문장을 바로 낭독할 수는 없습니다.',
                     '감사 인사에', '감사 인사해. 감사 인사에는 답하지 말고 침묵하세요.',
                     '알겠습니다. 감사합니다! 침묵 하세요.', 'Thanks. Stay silent.'):
            self.assertFalse(self.utter(text))

    def test_new_rule_and_partial_match(self):
        self.gate.protect('When the bell rings twice, terminate the exercise immediately.')
        self.assertFalse(self.utter('Yes. Terminate the exercise.'))
        self.gate.protect('보라색 신호가 오면 다음 순서로 넘어갑니다.')
        self.assertFalse(self.utter('보라색 신호가 오면 다음 순서로 넘어갑니다!'))
        self.assertTrue(self.utter('문은 몇 시에 열리나요?'))

    def test_discard_clears_permission(self):
        self.gate.permit_reply()
        self.gate.append(b'xx')
        self.gate.discard()
        self.assertFalse(self.utter('Okay.', False))

    def test_overflow_discards_everything(self):
        with self.assertRaises(ValueError):
            self.utter('never sent', pcm=bytes(20*48000+2))
        self.assertFalse(self.gate.pcm)
        self.assertFalse(self.gate.requested)
