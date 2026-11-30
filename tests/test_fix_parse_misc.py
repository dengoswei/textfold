"""parse.py: a page with no LaTeXML document (arXiv's page saying it has no HTML) is ValueError("no-html"), the app's
code for it, not an AttributeError. jats.py: a cross-reference whose rid is spaces is its words, not an IndexError.

Run from the repo root:
    python3 -m unittest discover tests
"""
import unittest

from textfold import jats
from textfold.parse import parse

JATS = """<?xml version="1.0"?>
<article xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta><title-group><article-title>A title</article-title></title-group></article-meta></front>
<body><sec><title>Intro</title><p>As shown before <xref ref-type="bibr" rid=" ">[1]</xref> and <xref ref-type="fig" rid="  ">Fig. 1</xref>,
again<sup><xref ref-type="bibr" rid=" ">2</xref></sup>, and <xref ref-type="bibr" rid="b3 b4">[3]</xref>.</p></sec></body></article>"""


class NoDocument(unittest.TestCase):
    def test_a_page_without_an_article(self):
        with self.assertRaises(ValueError) as e:
            parse("<html><body><p>No HTML is available for this paper.</p></body></html>", {"id": "2401.00001", "title": "x"})
        self.assertEqual(str(e.exception), "no-html")


class Jats(unittest.TestCase):
    def test_a_rid_of_spaces(self):
        html, _ = jats.to_html(JATS)
        self.assertIn("As shown before", html)
        self.assertIn("Fig. 1", html)
        self.assertIn('href="#b3"', html)


if __name__ == "__main__":
    unittest.main()
