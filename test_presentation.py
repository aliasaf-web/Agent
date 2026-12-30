from unittest import TestCase
import presentation as fmt


class Presentation(TestCase):
    def test_markdown(self):
        text = '# Setup\n\nHello **Debian**\n\n- one\n- two\n1. start'
        self.assertEqual(list(fmt.blocks(text)),[
            ('heading','Setup',''),('text','Hello **Debian**',''),
            ('list','•  one',''),('list','•  two',''),('list','1.  start','')])

    def test_code_preserves_spacing(self):
        fence = chr(96)*3
        sample = 'if a < b:\n    print("hello")\n\n# end'
        self.assertEqual(list(fmt.blocks(fence+'python\n'+sample+'\n'+fence)),
                         [('code',sample,'python')])

    def test_unfinished_code(self):
        self.assertEqual(list(fmt.blocks('~~~sh\necho hello')),[('code','echo hello','sh')])

    def test_markup(self):
        rendered = fmt.inline('**<tag>** A & B [example](https://example.org/?a=1&b=2)')
        self.assertIn('<b>&lt;tag&gt;</b>',rendered)
        self.assertIn('A &amp; B',rendered)
        self.assertIn('<a href="https://example.org/?a=1&amp;b=2">example</a>',rendered)
        self.assertNotIn('<a ',fmt.inline('[text](file:///etc)'))

    def test_preserve_news(self):
        story = 'Title\n30 Dec 2026 · 21:03 UTC\nSummary\nhttps://example.org/story'
        self.assertEqual(list(fmt.stories(story)),[
            ('Title','30 Dec 2026 · 21:03 UTC','Summary','https://example.org/story')])

    def test_web(self):
        text = 'Page A\nhttps://a.example.org\n\nPage B\nhttps://b.example.org'
        self.assertEqual([s[-1] for s in fmt.stories(text)],
                         ['https://a.example.org','https://b.example.org'])
        self.assertEqual(list(fmt.stories('No matches')),[('No matches','','','')])

    def test_search(self):
        log = [('You','Question'),('Agent','A Danish café')]
        self.assertTrue(fmt.matches(log,' CAFÉ '))
        self.assertTrue(fmt.matches(log,'question'))
        self.assertFalse(fmt.matches(log,'Other'))
