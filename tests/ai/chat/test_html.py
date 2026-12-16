"""Acceptance 17: the Telegram HTML sanitiser against adversarial input."""

from __future__ import annotations

import re

import pytest

from plantnurse.ai.html import plain_text, sanitise

CASES = [
    # a ">" inside a quoted attribute stays inside the tag and goes with it (QA5 html-escape-1)
    ('<a href="https://x.com/" title="a>b">x</a>', '<a href="https://x.com/">x</a>'),
    ("<b title='a>b'>x</b>", "<b>x</b>"),
    (
        '<a href="https://x.com/" title="oops>x</a>',
        '<a href="https://x.com/">x</a>',
    ),  # lone quote: still a tag
    ("plain text stays", "plain text stays"),
    (
        "<b>bold</b> and <i>it</i> <u>u</u> <s>s</s> <code>c</code>",
        "<b>bold</b> and <i>it</i> <u>u</u> <s>s</s> <code>c</code>",
    ),
    ("Hello <b>world", "Hello <b>world</b>"),  # an open tag is closed
    ("<b><i>x</b></i>", "<b><i>x</i></b>"),  # mis-nesting is repaired
    ("</b>stray close", "stray close"),
    ("a <script>alert(1)</script> b", "a alert(1) b"),  # unsupported tags go, their text stays
    # block tags leave newlines, never merged words
    ("<h1>Title</h1><p>para</p><br/><img src=x onerror=y>", "Title\n\npara"),
    ("Water:<br>one<br>two", "Water:\none\ntwo"),
    ("<ul><li>Light</li><li>Water</li></ul>", "• Light\n• Water"),
    ("Needs:<ol><li>a</li><li>b</li></ol>then", "Needs:\n• a\n• b\nthen"),
    ("<p>a</p><p>b</p>", "a\n\nb"),
    ("<div>a</div><div>b</div>", "a\n\nb"),
    ("a<br><br><br><br>b", "a\n\nb"),  # runs of blank lines collapse
    ("<br>", ""),
    ("<B>CAPS</B>", "<b>CAPS</b>"),
    ('<b onclick="x()">attrs go</b>', "<b>attrs go</b>"),
    (
        '<a href="https://example.com/a?b=1&c=2">ok</a>',
        '<a href="https://example.com/a?b=1&amp;c=2">ok</a>',
    ),
    ("<a href='javascript:alert(1)'>bad</a>", "bad"),  # a script link loses its tag
    ('<a href="data:text/html;base64,AAAA">bad</a>', "bad"),
    ("<a>no href</a>", "no href"),
    ("<pre><b>x</b><code>y</code></pre>", "<pre>x<code>y</code></pre>"),  # pre holds only code
    ("<code><b>x</b></code>", "<code>x</code>"),
    ("1 < 2 && 3 > 2", "1 &lt; 2 &amp;&amp; 3 &gt; 2"),
    (
        "&amp; &lt; &#39; &unknown;",
        "&amp; &lt; &#39; &amp;unknown;",
    ),  # entities stay, strays are escaped
    ("<<b>>", "&lt;<b>&gt;</b>"),
    ("<b", "&lt;b"),
    ("<blockquote>quote <b>bold</blockquote>", "<blockquote>quote <b>bold</b></blockquote>"),
    ("<!-- comment --><b>x</b>", "&lt;!-- comment --&gt;<b>x</b>"),
]


@pytest.mark.parametrize(("raw", "expected"), CASES)
def test_the_sanitiser(raw: str, expected: str) -> None:
    assert sanitise(raw) == expected


def test_the_output_is_always_balanced_and_uses_only_the_subset() -> None:
    nasty = (
        '<b><i><u><s><code><pre><a href="http://x"><blockquote></b></i></a></pre></code><div><span>'
        * 3
    )
    out = sanitise(nasty)
    tags = re.findall(r"<(/?)([a-z]+)", out)
    assert {name for _, name in tags} <= {"b", "i", "u", "s", "code", "pre", "a", "blockquote"}
    stack: list[str] = []
    for closing, name in tags:
        if closing:
            assert stack and stack.pop() == name
        else:
            stack.append(name)
    assert stack == []
    assert sanitise(out) == out  # sanitising twice changes nothing


def test_unbalanced_quotes_do_not_blow_up() -> None:
    import time

    start = time.perf_counter()
    sanitise("<a " + "x\" '" * 3000 + " no end")
    assert time.perf_counter() - start < 2


def test_plain_text_drops_tags_and_unescapes() -> None:
    assert (
        plain_text(sanitise("Use <b>bright</b> light &amp; 1 &lt; 2")) == "Use bright light & 1 < 2"
    )
