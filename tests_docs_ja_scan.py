#!/usr/bin/env python3
"""Check that the public product page contains real Japanese spans."""
from html.parser import HTMLParser
from pathlib import Path


class SpanParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.spans = []

    def handle_starttag(self, tag, attrs):
        if tag == "span":
            self.stack.append([dict(attrs).get("class", ""), []])

    def handle_endtag(self, tag):
        if tag == "span" and self.stack:
            cls, text = self.stack.pop()
            if cls in {"en", "ja"}:
                self.spans.append((cls, "".join(text).strip()))
            if self.stack:
                self.stack[-1][1].extend(text)

    def handle_data(self, data):
        for item in self.stack:
            item[1].append(data)


parser = SpanParser()
parser.feed((Path(__file__).parent / "docs" / "index.html").read_text(encoding="utf-8"))
en = [text for cls, text in parser.spans if cls == "en"]
ja = [text for cls, text in parser.spans if cls == "ja"]
bad_prefix = [text for text in ja if text.startswith("日本語")]
bad_script = [text for text in ja if not any("\u3040" <= char <= "\u9fff" for char in text)]
bad_equal = [pair for pair in zip(en, ja) if pair[0] == pair[1] and pair[0] not in {"ShellBot", "sfctl"}]
print(f"  ja spans={len(ja)} en spans={len(en)} prefix={len(bad_prefix)} equal={len(bad_equal)} no_japanese_script={len(bad_script)}")
if len(ja) != len(en) or bad_prefix or bad_equal or bad_script:
    for label, values in (("prefix", bad_prefix), ("equal", bad_equal), ("script", bad_script)):
        for value in values[:10]:
            print(f"  {label}: {value!r}")
    raise SystemExit(1)
