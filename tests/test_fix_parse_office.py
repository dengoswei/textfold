"""office.py: the files TextFold reads by itself. Their words read as words in Markdown (2*3*4, a backslash, `name`,
$x$), a Word formula still a formula; a CSV in Windows-1252 (German) and one in GB18030 (Chinese) each decoded as
written; an e-book's chapter without its <title> as a first paragraph, its XHTML's <?xml ... encoding=?> no error; a
PowerPoint whose relationships are absolute ("/ppt/slides/slide1.xml") read; a zip bomb refused (bad-file) before it is
unpacked; a sheet with one stray cell far out read quickly, as wide as its table. The files are written by hand.

Run from the repo root:
    python3 -m unittest discover tests
"""
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from textfold import markdown, office, pdfdoc, semantic

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
TYPES = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
         '<Default Extension="xml" ContentType="application/xml"/>'
         '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '</Relationships>')


def zipped(f, parts, extra=()):
    with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
        for name, size in extra:   # (a part of zeros, packed tight)
            with z.open(name, "w", force_zip64=True) as w:
                block = b"\0" * 2**20
                for _ in range(size // 2**20):
                    w.write(block)
    return f


def docx(f, body, extra=()):
    doc = f'<?xml version="1.0" encoding="UTF-8"?><w:document {W}><w:body>{body}</w:body></w:document>'
    return zipped(f, {"[Content_Types].xml": TYPES, "_rels/.rels": RELS, "word/document.xml": doc}, extra)


def para(text):
    return f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def stored(f, ext):
    """A file as TextFold stores it: its Markdown and its normalized HTML."""
    with tempfile.TemporaryDirectory() as tmp:
        out = office.convert(f, Path(tmp) / "out", ext)
        _, _, md = pdfdoc.to_markdown(pdfdoc.read_output(out), Path(f).name)
    return md, semantic.normalize(markdown.to_html(md)[0], resolve_img=lambda s: s)


class Words(unittest.TestCase):
    def test_markdown_marks_in_a_word_file_are_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = docx(Path(tmp) / "a.docx", para("Take 2*3*4 and C:\\temp\\new, call `run` for $x$ or $5 and $6, a_b_c, [x](y), x&lt;y &amp; ~~no~~.")
                     + '<w:p><w:r><w:t xml:space="preserve">The formula </w:t></w:r><m:oMath><m:r><m:t>a&lt;b</m:t></m:r></m:oMath>'
                       '<w:r><w:t xml:space="preserve"> holds.</w:t></w:r></w:p>')
            md, html = stored(f, "docx")
        self.assertIn("Take 2*3*4 and C:\\temp\\new, call `run` for $x$ or $5 and $6, a_b_c, [x](y), x&lt;y &amp; ~~no~~.", html)
        self.assertNotIn("<em>", html)
        self.assertNotIn("<code>", html)
        self.assertNotIn("<del>", html)
        self.assertNotIn('alttext="x"', html)
        self.assertIn('alttext="a&lt;b"', html)   # (Word's formula: still one)
        self.assertIn("$a<b$", md)

    def test_a_slide_table_shows_its_words_and_marks(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = pptx(Path(tmp) / "a.pptx", table=True)
            md, html = stored(f, "pptx")
        self.assertIn("<b>2*3</b>", html)
        self.assertNotIn("\\*", html)


class Csv(unittest.TestCase):
    def read(self, data):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(office.store, "codepage", lambda: "utf-8"):
            f = Path(tmp) / "a.csv"
            f.write_bytes(data)
            return stored(f, "csv")[1]

    def test_a_german_csv_in_windows_1252(self):
        html = self.read("Name;Stadt;Gruß\nMüller;Köln;Grüße\nÄußere;Straße;Füße\n".encode("cp1252"))
        for w in ("Müller", "Köln", "Grüße", "Äußere", "Straße", "Füße"):
            self.assertIn(w, html)
        self.assertNotIn("黮", html)

    def test_a_chinese_csv_in_gb18030(self):
        html = self.read("姓名,城市,职位\n张三,北京,经理\n李四,上海,工程师\n".encode("gb18030"))
        for w in ("姓名", "张三", "北京", "工程师"):
            self.assertIn(w, html)

    def test_the_decoding_itself(self):
        with mock.patch.object(office.store, "codepage", lambda: "utf-8"):
            self.assertEqual(office._decode(b"M\xfcller"), "Müller")
            self.assertEqual(office._decode("Informação,ações".encode("cp1252")), "Informação,ações")
            self.assertEqual(office._decode("中文,文件".encode("gb18030")), "中文,文件")
            self.assertEqual(office._decode("\ufeffa,b".encode("utf-8")), "a,b")
        with mock.patch.object(office.store, "codepage", lambda: "cp932"):   # (a Japanese Windows: its own codepage)
            self.assertEqual(office._decode("名前,東京".encode("cp932")), "名前,東京")


def epub(f, chapter):
    opf = ('<?xml version="1.0" encoding="UTF-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>A Book</dc:title></metadata>'
           '<manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/></manifest>'
           '<spine><itemref idref="c1"/></spine></package>')
    container = ('<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
                 '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
    return zipped(f, {"mimetype": "application/epub+zip", "META-INF/container.xml": container, "OEBPS/content.opf": opf,
                      "OEBPS/c1.xhtml": chapter})


class Epub(unittest.TestCase):
    def test_a_chapter_without_its_title_and_xml_declaration(self):
        chapter = ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml"><head>'
                   '<title>Chapter File Title</title><meta charset="utf-8"/><link rel="stylesheet" href="s.css"/></head>'
                   '<body><h1>One</h1><p>The first paragraph of the chapter, its own words.</p></body></html>')
        with tempfile.TemporaryDirectory() as tmp:
            md, html = stored(epub(Path(tmp) / "a.epub", chapter), "epub")
        self.assertNotIn("Chapter File Title", md)
        self.assertIn("The first paragraph of the chapter", md)
        self.assertTrue(md.lstrip().startswith("#"), md)   # (its heading first)

    def test_a_fragment_is_still_a_fragment(self):
        root = office._fragment("<p>one</p><p>two</p>")
        self.assertEqual([c.tag for c in root], ["p", "p"])


def pptx(f, table=False, absolute=True):
    p = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    pres = f'<?xml version="1.0" encoding="UTF-8"?><p:presentation {p}><p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst></p:presentation>'
    target = "/ppt/slides/slide1.xml" if absolute else "slides/slide1.xml"
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="{target}"/></Relationships>')
    shape = ('<p:sp><p:nvSpPr><p:cNvPr id="2" name="t"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:txBody><a:p><a:r><a:t>'
             'Words on the slide, 2*3 of them.</a:t></a:r></a:p></p:txBody></p:sp>')
    if table:
        shape += ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="3" name="g"/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>'
                  '<a:graphic><a:graphicData><a:tbl><a:tr><a:tc><a:txBody><a:p><a:r><a:rPr b="1"/><a:t>2*3</a:t></a:r></a:p></a:txBody></a:tc>'
                  '</a:tr></a:tbl></a:graphicData></a:graphic></p:graphicFrame>')
    slide = f'<?xml version="1.0" encoding="UTF-8"?><p:sld {p}><p:cSld><p:spTree>{shape}</p:spTree></p:cSld></p:sld>'
    return zipped(f, {"ppt/presentation.xml": pres, "ppt/_rels/presentation.xml.rels": rels, "ppt/slides/slide1.xml": slide})


class Pptx(unittest.TestCase):
    def test_absolute_relationships(self):
        for absolute in (True, False):
            with tempfile.TemporaryDirectory() as tmp:
                md, _ = stored(pptx(Path(tmp) / "a.pptx", absolute=absolute), "pptx")
            self.assertIn("Words on the slide, 2\\*3 of them.", md)


class Bombs(unittest.TestCase):
    def test_a_zip_bomb_is_refused_unread(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = docx(Path(tmp) / "bomb.docx", para("Hello."), extra=[("word/media/zeros.bin", 120 * 2**20)])
            self.assertLess(f.stat().st_size, 2**20)
            with mock.patch.object(zipfile.ZipFile, "read", side_effect=AssertionError("read")), self.assertRaises(ValueError) as e:
                office.convert(f, Path(tmp) / "out", "docx")
            self.assertEqual(str(e.exception), "bad-file")
            for ext, make in (("pptx", pptx), ("epub", lambda g: epub(g, "<html><body><p>x</p></body></html>"))):
                g = make(Path(tmp) / f"a.{ext}")
                with zipfile.ZipFile(g, "a") as z, z.open("zeros.bin", "w", force_zip64=True) as w:
                    for _ in range(110):
                        w.write(b"\0" * 2**20)
                with self.assertRaises(ValueError):
                    office.convert(g, Path(tmp) / "out", ext)

    def test_a_tightly_packed_part_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = docx(Path(tmp) / "bomb.docx", para("Hello."), extra=[("word/media/zeros.bin", 20 * 2**20)])
            with self.assertRaises(ValueError):
                office.convert(f, Path(tmp) / "out", "docx")

    def test_a_word_file_without_formulas_is_given_as_it_is(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = docx(Path(tmp) / "a.docx", para("No formula here.")).read_bytes()
        self.assertEqual(office._with_math(data).getvalue(), data)


class Sheets(unittest.TestCase):
    def test_a_stray_cell_far_out(self):
        import openpyxl
        with tempfile.TemporaryDirectory() as tmp:
            wb = openpyxl.Workbook()
            ws = wb.active
            for i in range(1, 400):
                ws.append([f"row {i}", i, i * 2])
            ws["XFD1"] = "stray"
            f = Path(tmp) / "a.xlsx"
            wb.save(f)
            widths, grid = [], office._grid

            def seen(rows):
                widths.extend(len(r) for r in rows)
                return grid(rows)
            with mock.patch.object(office, "_grid", seen):
                _, html = stored(f, "xlsx")
        self.assertLessEqual(max(widths), office.MAX_COLS)   # (read no wider: not 16384 cells a row)
        self.assertIn("row 399", html)
        self.assertNotIn("stray", html)
        self.assertLessEqual(html.split("</tr>")[0].count("<th"), office.MAX_COLS)


if __name__ == "__main__":
    unittest.main()
