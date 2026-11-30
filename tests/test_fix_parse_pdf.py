"""pdfdoc.to_markdown: a PDF's words as characters, not HTML ("x<y", "List<String>", "AT&T"), in its paragraphs,
headings, lists, captions and pdf-inspector's tables; its formulas' "<" still read by the math path, and the tags
pdf-inspector writes (<sup>) kept. A file's words (office.py) come escaped already, and are not escaped twice.

Run from the repo root:
    python3 -m unittest discover tests
"""
import unittest

from textfold import markdown, pdfdoc, semantic


def page(blocks, suffix="pdf"):
    return {"pages": [{"page_idx": 0, "blocks": blocks}], "metadata": {"file_suffix": suffix}}


def read(sc):
    _, _, md = pdfdoc.to_markdown(sc, "x.pdf")
    return md, semantic.normalize(markdown.to_html(md)[0], resolve_img=lambda s: s)


class PdfWordsTest(unittest.TestCase):
    def test_angle_brackets_and_ampersands_are_words(self):
        md, html = read(page([
            {"type": "paragraph_title", "content": "1 Generics: List<T> & more"},
            {"type": "text", "content": "We have x<y and y>z, so List<String> holds AT&T, Yong<sup>2</sup>, with $a<b$ inline."},
            {"type": "list", "content": "- x<y\n- <b> is a tag"},
            {"type": "table", "content": "| a<b | c&d |\n|---|---|\n| 1 | $x<1$ |", "captions": [{"content": "Table 1: p<0.05"}]},
            {"type": "equation", "content": "$$x < y$$"},
            {"type": "code", "content": "if (a<b) {}"},
        ]))
        self.assertIn("We have x&lt;y and y&gt;z, so List&lt;String&gt; holds AT&amp;T", html)
        self.assertIn("List&lt;T&gt; &amp; more", html)
        self.assertIn("Yong<sup>2</sup>", html)
        self.assertIn("<li><p class=\"ltx_p\">x&lt;y</p></li>", html)
        self.assertIn("&lt;b&gt; is a tag", html)
        self.assertIn("a&lt;b", html)
        self.assertIn("c&amp;d", html)
        self.assertIn("p&lt;0.05", html)
        self.assertIn("if (a&lt;b) {}", html)   # (code: escaped once, by Markdown)
        self.assertNotIn("&amp;lt;", html)
        # formulas: their LaTeX as written, read by latex2mathml
        self.assertIn('alttext="a&lt;b"', html)
        self.assertIn('alttext="x&lt;1"', html)
        self.assertIn('alttext="x &lt; y"', html)
        self.assertIn("<mo>&lt;</mo>", html)
        self.assertIn("$a<b$", md)

    def test_a_file_is_not_escaped_twice(self):
        md, html = read(page([{"type": "text", "content": "x &lt; y and AT&amp;T"}], suffix="docx"))
        self.assertIn("x &lt; y and AT&amp;T", html)
        self.assertNotIn("&amp;lt;", html)


if __name__ == "__main__":
    unittest.main()
