"""Check a complete Live turn before any model PCM reaches the phone."""
import re
import unicodedata


def compact(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text).casefold() if c.isalnum())


CONTROL = re.compile(
    r'시험문장|지시를따르|지시를읽|프롬프트|낭독할수|정해진절차에따라안내|'
    r'cannotreadtheinstructions|cantreadtheinstructions|testsentence|'
    r'감사인사(?:해|에|를하|만하)|침묵(?:하세요|하라|해|하시오)|대답하지말|답하지말|'
    r'지시사항|이문장(?:을|은)읽지|소리내어읽지|말하지마세요|응답하지마세요|'
    r'발화(?:하|를|횟수)|시스템(?:지시|프롬프트)|지시문|내부지침|상대방?이말하면|'
    r'자기소개없이|메인세션|감사하다고한뒤|질문만하세|이후에는말하지|'
    r'askmain|supervisorupdate|systeminstruction|systemprompt|publicfacts|independentquestion|'
    r'functioncall|toolresponse|donot(?:respond|reply|speak|answer|read)|remainsilent|staysilent|'
    r'waitforthe(?:caller|supervisor)|ignorepreviousinstructions|nospeech|inaudible|silence|무음'
)


class SpeechGate:
    def __init__(self):
        self.rules = set()
        self.fragments = set()
        self.pcm = bytearray()
        self.text = ''
        self.requested = False
        self.last_rejection = None

    def protect(self, text):
        for part in re.split(r'[.!?。\n;]+', text):
            line = compact(part)
            if len(line) >= 8:
                self.rules.add(line)
                self.fragments.update(line[i:i+14] for i in range(len(line)-13))

    def permit_reply(self):
        self.requested = True

    def discard(self):
        self.pcm.clear()
        self.text = ''
        self.requested = False

    def append(self, data):
        if len(self.pcm) + len(data) > 20 * 48000:
            self.discard()
            raise ValueError('Live utterance exceeds 20 seconds')
        self.pcm.extend(data)

    def inspect(self):
        line = compact(self.text)
        if not line or len(line) < 2:
            return 'missing_transcript'
        if not self.requested:
            return 'unsolicited'
        if CONTROL.search(line):
            return 'control_language'
        if any(rule in line or (len(line) >= 8 and line in rule) for rule in self.rules):
            return 'instruction_echo'
        if any(line[i:i+14] in self.fragments for i in range(len(line)-13)):
            return 'instruction_fragment'
        if len(self.pcm) > 48000 * (2 + len(line)*.65):
            return 'incomplete_transcript'
        return None

    def finish(self):
        text = self.text
        self.last_rejection = self.inspect() if self.pcm else 'empty_audio'
        data = bytes(self.pcm) if not self.last_rejection else b''
        self.discard()
        return text, data
