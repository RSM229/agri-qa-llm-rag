"""Clean derived retrieval text without changing original source files."""
import re
from html.parser import HTMLParser

_HTML = re.compile(r'</?(?:p|div|span|strong|em|br|table|tr|td|th|ul|ol|li|a|h[1-6]|script|style)\b', re.I)
_TRAILING_TAG = re.compile(r'</?(?:p|div|span|strong|em|br|table|tr|td|th|ul|ol|li|a|h[1-6]|script|style)\b[^>]*$', re.I)


class _TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.hidden += 1
        elif tag in ('p', 'div', 'br', 'li', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.hidden = max(0, self.hidden - 1)
        elif tag in ('p', 'div', 'li', 'tr'):
            self.parts.append('\n')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def clean_retrieval_text(text: str) -> str:
    text = re.sub(r'<!--.*?-->', '', text or '', flags=re.S)
    if _HTML.search(text):
        parser = _TextParser()
        parser.feed(_TRAILING_TAG.sub('', text))
        parser.close()
        text = ''.join(parser.parts)
    return re.sub(r'\n{3,}', '\n\n', text).strip()
