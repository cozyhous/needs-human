"""The blocks of a body: what is text, what is quoted, and what GitHub shows as code or not at all."""

from __future__ import annotations

import itertools
import time
import unittest

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import markdown
from nhctl.markdown import CODE, HEADING, RULE, TEXT

# The flags of code, and of what is quoted or deleted
SAMPLE = markdown._CODE | markdown._FOREIGN


class BlocksTest(unittest.TestCase):
    def shown(self, text: str) -> list:
        """(kind, text) of every block, with "> " before what is quoted."""
        return [(block.kind, ("> " if block.quoted else "") + block.text) for block in markdown.blocks(text)]

    def check(self, cases: dict) -> None:
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(self.shown(text), expected)

    def test_paragraphs_and_headings(self):
        self.check({
            "": [],
            "a\n b\n\nc": [(TEXT, "a\nb"), (TEXT, "c")],
            "a\r\nb\rc": [(TEXT, "a\nb\nc")],
            "# a\n###### b ##\n####### c\n#d": [(HEADING, "a"), (HEADING, "b"), (TEXT, "####### c\n#d")],
            "a\n---\nb": [(TEXT, "a"), (RULE, ""), (TEXT, "b")],
            "a\nb\n===\nc\n--\nd": [(HEADING, "a\nb"), (HEADING, "c"), (TEXT, "d")],
            "===\na": [(TEXT, "===\na")],
            "- a\n===\n> b\n===": [(TEXT, "a\n==="), (TEXT, "> b"), (TEXT, "===")],
            "* * *\n- - -\n___\n--": [(RULE, ""), (RULE, ""), (RULE, ""), (TEXT, "--")],
        })
        self.assertEqual([block.level for block in markdown.blocks("# a\n### b\nc\n\nd\n=\ne\n--")], [1, 3, 0, 1, 2])

    def test_code(self):
        self.check({
            "```\na\n```\nb": [(CODE, ""), (TEXT, "b")],
            "~~~~\n~~~\n```\na\n~~~~~\nb": [(CODE, ""), (TEXT, "b")],
            "```\na\n``` b\n    ```\nc": [(CODE, "")],
            "``` a ` b\nc": [(TEXT, "``` a ` b\nc")],
            "a\n    b\n\n    c\nd": [(TEXT, "a\nb"), (CODE, ""), (TEXT, "d")],
            "\ta": [(CODE, "")],
            "<pre>\na\n</pre>\nb": [(CODE, ""), (TEXT, "b")],
        })

    def test_code_in_lists_and_quotes(self):
        """The end of a fence stands in the same list item or quote as its start."""
        self.check({
            "- ~~~\n  a\n  ~~~\n\nb": [(CODE, ""), (TEXT, "b")],
            "1. ```\n   a\n\n   b\n   ```\n2. c": [(CODE, ""), (TEXT, "c")],
            "- ```\n  a\nb": [(CODE, ""), (TEXT, "b")],
            "> ```\n> a\n> ```\n> b": [(CODE, "> "), (TEXT, "> b")],
            "> ```\n> a\nb": [(CODE, "> "), (TEXT, "b")],
            "- a\n\n      b": [(TEXT, "a"), (CODE, "")],
            "- a\n\n    b": [(TEXT, "a"), (TEXT, "b")],
            "-     a\n\n  b": [(CODE, ""), (TEXT, "b")],
            "-\n\n      a": [(CODE, "")],
        })

    def test_lists_and_quotes(self):
        self.check({
            "- a\n- b\n+ c\n* d": [(TEXT, letter) for letter in "abcd"],
            "a\n2. b\n1. c\n- d": [(TEXT, "a\n2. b"), (TEXT, "c"), (TEXT, "d")],
            "- a\nb": [(TEXT, "a\nb")],
            "- a\n  - > b\n  c": [(TEXT, "a"), (TEXT, "> b"), (TEXT, "c")],
            "> a\n> > b\n\n> c": [(TEXT, "> a"), (TEXT, "> b"), (TEXT, "> c")],
            "> a\nb": [(TEXT, "> a"), (TEXT, "b")],
        })

    def test_comments(self):
        self.check({
            "<!-- a -->": [],
            "<!-- a --> b": [(TEXT, "b")],
            "<!--\na\n\nb\n-->\nc": [(TEXT, "c")],
            "a <!-- b\nc --> d": [(TEXT, "a  d")],
            "a <!-- b\n\nc -->": [(TEXT, "a <!-- b"), (TEXT, "c -->")],
            "a\n<!-- b": [(TEXT, "a")],
            "<!-- a --> <!-- b\nc": [],
            "- <!-- a\nb -->\nc": [(TEXT, "c")],
            "    <!--\n\na": [(CODE, ""), (TEXT, "a")],
            "`<!--` a\n-->": [(TEXT, "`<!--` a\n-->")],
            "\\<!-- a -->": [(TEXT, "\\<!-- a -->")],
            "# a <!-- b -->": [(HEADING, "a")],
        })

    def test_link_definitions(self):
        """GitHub shows nothing where a link is defined."""
        self.check({
            "[a]: https://e.com/1": [],
            "[a]: <https://e.com/1> \"title\"\nb": [(TEXT, "b")],
            "b\n[a]: https://e.com/1": [(TEXT, "b\n[a]: https://e.com/1")],
            "[^1]: https://e.com/1": [(TEXT, "[^1]: https://e.com/1")],
            "[ ]: https://e.com/1": [(TEXT, "[ ]: https://e.com/1")],
        })


class InsideTest(unittest.TestCase):
    """What is code, a quote, deleted or a link inside a paragraph."""

    def samples(self, text: str) -> list:
        """The words of each block that the author does not say, or not any more."""
        return [["".join(block.text[place] for place in places) for sample, places in itertools.groupby(range(len(block.text)), lambda place: bool(block.flags[place] & SAMPLE)) if sample]
                for block in markdown.blocks(text)]

    def links(self, text: str) -> list:
        return [link for block in markdown.blocks(text) for link in block.links]

    def test_code(self):
        for text, samples in (("a `b` c", ["b"]), ("``a ` b`` c", ["a ` b"]), ("`a\nb` c", ["a\nb"]), ("`a", []), ("``a`", []), ("\\`a\\`", []), ("`a\\` b", ["a\\"]),
                              ("<code>a</code> b", ["a"]), ("<kbd>a\nb</kbd>", ["a\nb"]), ("[`a`](https://e.com/1)", ["a"]), ("`a <!-- b` c", ["a <!-- b"])):
            with self.subTest(text):
                self.assertEqual(self.samples(text), [samples])

    def test_quoted_and_deleted_text(self):
        for text, samples in (("~~a~~ b", [["a"]]), ("~a~ b", [["a"]]), ("~~ a ~~", [[]]), ("~~a~", [[]]), ("a:~~b~~ c", [["b"]]), ("a~~b~~c", [["b"]]), ("a~~(b)~~ c", [[]]), ("a ~~b.~~c", [[]]), ("a ~~b.~~ c", [["b."]]), ("a ~~~b~~~ c", [[]]),
                              ("a ~~b ~c~~ d~ e", [[]]), ("a ~~b~c~~ d", [["b~c"]]), ("a ~~b~~~~c~~ d", [["b~~~~c"]]), ("~~a [b~~ c](d) e~~ f", [["a [b~~ c](d) e"]]), ("[~~a~~ b](c)", [["a"]]), ("~~a `b~~` c~~", [["a `b~~` c"]]), ("a\\~~b~~", [[]]), ("a ~ b ~ c", [[]]), ("https://e.com/~a~/b", [[]]), ("<del>a</del> <s>b</s>", [["a", "b"]]),
                              ("<q>a <code>b</code> c</q> d", [["a <code>b</code> c"]]), ("<blockquote>a\n\nb</blockquote> c\n\nd", [["a"], ["b"], []]), ("a </q> b", [[]]), ("<b>a</b>", [[]]),
                              ("a <q>b\n\nc", [["b"], ["c"]])):
            with self.subTest(text):
                self.assertEqual(self.samples(text), samples)


    def test_links(self):
        one = "https://e.com/1"
        for text, links in ((f"[a]({one})", [one]), (f"[{one}](https://e.com/2)", ["https://e.com/2"]), (f"[a](<{one}> 'b')", [one]), (f"[a]( {one}\n\"b\" )", [one]), (f"![a]({one})", []),
                            (f"[![a](https://e.com/2)]({one})", [one]), (f"[a][b]\n\n[B]: {one}", [one]), (f"[a]\n\n[a]: {one} 'b'", [one]), (f"[a][]\n\n[a]: <{one}>", [one]), (f"[a]: {one}", []),
                            (f"[a] ({one})", [one]), (f"\\[a]({one})", [one]), (f"<{one}>", [one]), (f"<a href='{one}'>b</a>", []), (f"<a name='b'></a> {one}", []), (f"{one} <a href='https://e.com/2'>b</a>", [one]), (f"<a href='https://e.com/2'>b</a>\n\n{one}", [one]), (f"[a <a>b</a>]({one})", []), (f"<abbr>a</abbr> {one}", [one]),
                            (one, [one]), (f"{one}.", [one]), (f"({one})", [one]), (f"{one}(a)", [f"{one}(a)"]), (f"{one}~a", [f"{one}~a"]), (f"{one}.a", [f"{one}.a"]), (f"~~{one}~~", [one]),
                            (f"**{one}**", [one]), (f"a{one}", []), (f"{one}<!-- a -->2", [one]), (f"{one}\u3042", [f"{one}\u3042"]), (f"({one})\u3042", [f"{one})\u3042"]), (f"{one} \u3042", [one]), (f"{one}<b>\u3042</b>", [one]),
                            # Without a space, GitHub takes what follows into the address, except inside brackets.
                            (f"{one}[a](b)", [f"{one}[a](b)"]), (f"{one}`a`", [f"{one}`a`"]), (f"a {one}]b", [f"{one}]b"]), (f"[{one}]b", [one]), (f"[a {one}`b`", [one]), (f"[a] {one}`b`", [f"{one}`b`"]), (f"|{one}|a|", [f"{one}|a|"]), (f"|a|b|\n|-|-|\n|{one}|a|", [one]), (f"|a|b|\n|-|\n{one}|a", [f"{one}|a"]), (f"a\n|\n{one}|a", [f"{one}|a"]), (f"a|b\n-|x\n{one}|a", [f"{one}|a"]), (f"|a|\n|-|\n|b|{one}|", []), (f"|a|\n|-|\n|{one}|b|", [one]), (f"|a|\n|-|\n|b|[c]({one})", []), (f"a\n:-:\nb | {one}", []),
                            (f"|a|b|\n|-|-|\n|[a|b][c]|\n\n[c]: {one}", []), (f"|a\\|b|\n|-|\n|{one}|", [one]), (f"|a\\\\|b|\n|-|\n|{one}|", [one]), (f"|a\\\\|b|\n|-|-|\n|a|{one}|", [f"{one}|"]), (f"a|b\n:-:|-\n{one}|a", [one]), (f"{one}|b\n-|-", [one]), (f"`{one}`", []), (f"<code>{one}</code>", []), (f"<!-- {one} -->", []),
                            (f"[a]({one}?b=1&amp;c=2)", [f"{one}?b=1&amp;c=2"]), (f"# {one}", [one]), (f"> {one}", [one]), (f"```\n{one}\n```", [])):
            with self.subTest(text):
                self.assertEqual(self.links(text), links)

    def test_links_in_html(self):
        """Below such a tag, up to a blank line, GitHub reads HTML: addresses become links, the marks of Markdown do not."""
        one = "https://e.com/1"
        for text, links in ((f"<div>\n[a](<{one}>)", []), (f"a\n<div>\n[a](<{one}>)", []), (f"</div>\n<{one}>", []), (f"<div>\n[a][b]\n\n[b]: {one}", []), (f"<span>\n[a](<{one}>)", []), (f"<div>\n[a]({one})", [one]), (f"<div>\n{one}", [one]),
                            (f"<div>\n\n[a](<{one}>)", [one]), (f"<span>a</span>\n[a](<{one}>)", [one]), (f"a\n<span>\n[a](<{one}>)", [one]), (f"<{one}>\n[a](<{one}>)", [one, one]), (f"[a](<{one}>)\n<div>\n[a](<{one}>)", [one])):
            with self.subTest(text):
                self.assertEqual(self.links(text), links)

    def test_links_that_cannot_be_clicked(self):
        one, two = "https://e.com/1", "https://e.com/2"
        for text, links in ((f"[]({one})", []), (f"[ ]({one}) a", []), (f"[&nbsp;]({one})", []), (f"[<b></b>]({one})", []), (f"[<!-- a -->]({one})", []),
                            (f"![<{one}>](a.png)", []), (f"![a [b]({one})](a.png)", []), (f"![{one}](a.png)", []), (f"`[a]({one})`", []),
                            (f"[~~a~~]({one})", [one]), (f"[`a`]({one})", [one]), (f"[![](a.png)]({one})", [one]), (f"[<img src='a.png'>]({one})", [one]),
                            (f"[a <{one}>]({two})", [one, two]), (f"[a [b]({one}) c]({two})", [one, two]), (f"[[b]({one}) ![[c]({two})](a.png)", [one])):
            with self.subTest(text):
                self.assertEqual(self.links(text), links)

    def said(self, text: str) -> str:
        """What a reader sees of all blocks as the words of the author."""
        return " ".join("".join(letter for block in markdown.blocks(text) for letter, _is_code in block.letters()).split())

    def test_what_a_reader_sees(self):
        for text, words in (("a `b` c", "a b c"), ("` a `", "a"), ("**a**", "**a**"), ("~~a~~ b", "b"), ("~~a\nb~~ c", "c"), ("<code>a</code>", "a"), ("<q>a</q> b", "b"), ("a <!-- b --> c", "a c"), ("`a", "`a"),
                            ("<a / b>", "<a / b>"), ("[a](https://e.com 'b') c", "a c"), ("[a][b]\n\n[b]: c", "a"), ("<https://e.com>", "https://e.com"), ("![a](b.png) c", "c"), ("a&amp;b &lt;c&gt;", "a&b <c>"), ("`&amp;`", "&amp;"),
                            ("a&copy b", "a&copy b"), ("a\u200b\ufeffb\u00a0c", "ab c"), ("\\<a\\>", "<a>"), ("a\n b", "a b"),
                            # Code and deleted text inside each other
                            ("<code>a <del>b</del> c</code> d", "a c d"), ("<del>a <code>b</code> c</del> d", "d"), ("<del>a <code>b</del> c</code> d", "c d"), ("<code><del>a", ""), ("<q><del>a</q> b</del> c", "b c"),
                            # A cell of a table for which the head has no column
                            ("|a|\n|-|\n|b|c|", "|a| |-| |b|")):
            with self.subTest(text):
                self.assertEqual(self.said(text), words)
        # U+2800 is a letter of Braille without a dot.
        for text in ("` `", "&nbsp;", "&#160;", "&#x200B;", "\u200b", "\u2800", "[](https://e.com)", "![](https://e.com)", "<b></b>", "~~a~~", "<q>a</q>", "<img src='a.png' alt='b'>"):
            with self.subTest(text):
                self.assertEqual(self.said(text), "")
        (block,) = markdown.blocks("a `b` ~~c~~ d")
        self.assertEqual("".join("X" if is_code else letter for letter, is_code in block.letters()), "a X  d")

    def test_long_text(self):
        """Marks that are never closed do not slow the reader down."""
        for mark in ("`", "[", "](", "~a ", "<q>", "<!-- ", "[a](", "> ", "- ", "https://e.com/", "*", "\\", "[a](b)", "<a href=b>", "`a`\n", "~~a~~\n", "![", "&amp;", "<https://e.com/1>", "<code><del>", "<del></del><code></code>", "a|b\n-|-\n", "\n| ", "-|", "<div>\n", "| -"):
            with self.subTest(mark):
                started = time.monotonic()
                markdown.blocks(mark * (6000 // len(mark)))
                self.assertLess(time.monotonic() - started, 5)


if __name__ == "__main__":
    unittest.main()
