"""webpage.py: a page in Chinese, Japanese or Thai (no spaces between its words) is read, not refused as web-notext; a
class that hides an element on a phone only ("hidden md:block", "d-none d-md-block") leaves it in; an XHTML page that
names its encoding (<?xml ... encoding=?>) is read as text; a charset Python does not know (utf8mb4) is read as UTF-8.
No network: the page is given.

Run from the repo root:
    python3 -m unittest discover tests
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textfold import store, webpage

ZH = "这是一篇关于城市交通的文章，讨论了公共交通、步行和自行车在城市生活中的作用，以及规划者如何平衡这些需求。"
TH = "บทความนี้กล่าวถึงการขนส่งสาธารณะในเมืองและบทบาทของการเดินและการปั่นจักรยานในชีวิตประจำวันของผู้คน"
ZH_PARAS = [ZH, "第二段说明了地铁线路的扩展如何改变了郊区居民每天上下班所需要的时间和费用。",
            "第三段比较了几个城市的自行车道网络，并指出安全的道路设计会让更多的人愿意骑车出行。",
            "最后一段总结了文章的观点：好的交通规划需要倾听市民的声音，并且要考虑长期的环境影响。"]
TH_PARAS = [TH, "ย่อหน้าที่สองอธิบายว่ารถไฟฟ้าสายใหม่เปลี่ยนเวลาเดินทางของผู้คนที่อาศัยอยู่ชานเมืองอย่างไร",
            "ย่อหน้าที่สามเปรียบเทียบเส้นทางจักรยานของหลายเมืองและชี้ว่าถนนที่ปลอดภัยทำให้คนอยากปั่นมากขึ้น",
            "ย่อหน้าสุดท้ายสรุปว่าการวางแผนการขนส่งที่ดีต้องฟังเสียงของประชาชนและคิดถึงสิ่งแวดล้อมในระยะยาว"]


def page(body, title="一篇文章"):
    return f"<html><head><title>{title}</title></head><body><article><h1>{title}</h1>{body}</article></body></html>"


class Words(unittest.TestCase):
    def test_unspaced_scripts_are_counted_as_words(self):
        self.assertGreaterEqual(webpage.word_count(ZH * 4), webpage.MIN_WORDS)
        self.assertGreaterEqual(webpage.word_count(TH * 4), webpage.MIN_WORDS)
        self.assertEqual(webpage.word_count("three short words"), 3)
        self.assertLess(webpage.word_count("太短了"), webpage.MIN_WORDS)

    def test_a_chinese_page_is_read(self):
        md, _, _ = webpage.read(page("".join(f"<p>{x}</p>" for x in ZH_PARAS)), "https://zh.example.org/a")
        self.assertIn("城市交通", md)

    def test_a_thai_page_is_read(self):
        md, _, _ = webpage.read(page("".join(f"<p>{x}</p>" for x in TH_PARAS), "บทความ"), "https://th.example.org/a")
        self.assertIn("การขนส่งสาธารณะ", md)

    def test_a_short_page_is_still_refused(self):
        with self.assertRaises(ValueError) as e:
            webpage.read(page("<p>太短了。</p>"), "https://zh.example.org/b")
        self.assertEqual(str(e.exception), "web-notext")


class Hidden(unittest.TestCase):
    def test_hidden_on_a_phone_only_is_kept(self):
        root = webpage.visible('<html><body><div class="hidden md:block">wide one</div><div class="d-none d-md-block">wide two</div>'
                               '<div class="hidden">gone one</div><div class="d-none">gone two</div><span class="sr-only">gone three</span>'
                               '</body></html>', "https://example.org/")
        text = root.text_content()
        self.assertIn("wide one", text)
        self.assertIn("wide two", text)
        for gone in ("gone one", "gone two", "gone three"):
            self.assertNotIn(gone, text)


class Encodings(unittest.TestCase):
    def test_xhtml_with_its_encoding_named_is_read_as_text(self):
        root = webpage.visible('<?xml version="1.0" encoding="utf-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml"><body><p>Grüße</p></body></html>',
                               "https://example.org/")
        self.assertIn("Grüße", root.text_content())

    def test_an_unknown_charset_is_read_as_utf8(self):
        body = "".join(f"<p>{x}</p>" for x in ZH_PARAS)
        html = '<?xml version="1.0" encoding="utf-8"?>' + page(body)
        url = "https://zh.example.org/c"
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(store, "DATA", Path(tmp)), \
                mock.patch.object(webpage, "_get", lambda u: (html.encode(), url, "utf8mb4")), \
                mock.patch.object(webpage.local, "prefetch", lambda srcs: {}):
            pid = webpage.register(url)
            webpage.fetch(pid)
            self.assertIn("城市交通", (store.pdir(pid) / "source.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
