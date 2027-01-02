import json
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import engine
import presentation


class Conversation(unittest.TestCase):
    def test_copy_all(self):
        log = [['You','hi'],['Agent','Hello!']]*7
        log += [['You','Read this'],['Shell','Exit 0\nsome <text>'],
                ['Agent','~~~sh\nprintf "hi"\n~~~'],['News','News\nhttps://example.org/story']]
        copied = presentation.transcript_text(log)
        self.assertEqual(copied.count('You\nhi\n\nAgent\nHello!'),7)
        self.assertTrue(copied.endswith('You\nRead this\n\nShell\nExit 0\nsome <text>\n\n'
                                        'Agent\n~~~sh\nprintf "hi"\n~~~\n\nNews\nNews\nhttps://example.org/story'))
        self.assertEqual(presentation.transcript_text([]),'')

    @patch('engine.perform')
    def test_vague_followup_search_is_never_sent(self,perform):
        ask = Mock(side_effect=[json.dumps(dict(action='search',query=word))
                                for word in ['current','latest','the latest version']])
        approve = Mock()
        result = engine.run(ask,[dict(role='user',content='is it the latest')],Path.cwd(),
                            approve,Mock(),threading.Event())
        self.assertIn('Which subject',result)
        approve.assert_not_called()
        perform.assert_not_called()

    @patch('engine.perform',return_value='Release\nhttps://example.org/release')
    def test_model_can_correct_query(self,perform):
        ask = Mock(side_effect=['{"action":"search","query":"latest"}',
                                '{"action":"search","query":"Firefox latest release"}','Found it.'])
        approve = Mock(return_value=True)
        engine.run(ask,[dict(role='user',content='is this the latest version?')],Path.cwd(),
                   approve,Mock(),threading.Event())
        approve.assert_called_once_with(dict(action='search',query='Firefox latest release'))
        perform.assert_called_once()
