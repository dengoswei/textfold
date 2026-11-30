"""local.Images: a picture a page, an e-book or a Word file names is read from the open web only, not from this
computer, its network or a cloud's metadata (a page cannot have TextFold ask them for it), and a redirect is checked
as the first address is. TEXTFOLD_LOCAL_PICTURES=1 (local.LOCAL_PICTURES) lets a test's own server be read. The
server here is this computer's own; nothing else is reached.

Run from the repo root:
    python3 -m unittest discover tests
"""
import io
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from textfold import local


def png():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(buf, "PNG")
    return buf.getvalue()


class Server(BaseHTTPRequestHandler):
    hits = []

    def do_GET(self):
        Server.hits.append(self.path)
        if self.path == "/hop":
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/pic.png")
            self.end_headers()
            return
        body = png()
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class Addresses(unittest.TestCase):
    def test_off_the_open_web(self):
        for url in ("http://127.0.0.1/a.png", "http://127.1.2.3:8080/a.png", "http://localhost/a.png", "http://10.0.0.5/a.png",
                    "http://192.168.1.1/a.png", "http://172.16.0.1/a.png", "http://169.254.169.254/latest/meta-data/",
                    "http://[::1]/a.png", "http://[::ffff:127.0.0.1]/a.png", "http://[fe80::1]/a.png", "http://0.0.0.0/a.png",
                    "http://224.0.0.1/a.png", "http://100.64.0.1/a.png", "ftp://8.8.8.8/a.png", "file:///etc/passwd", "http:///a.png"):
            self.assertFalse(local.public(url), url)

    def test_on_the_open_web(self):
        for url in ("http://8.8.8.8/a.png", "https://1.1.1.1/a.png", "http://[2606:4700:4700::1111]/a.png"):
            self.assertTrue(local.public(url), url)


class Pictures(unittest.TestCase):
    def setUp(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"
        self.tmp = Path(tempfile.mkdtemp())
        Server.hits = []

    def test_this_computer_is_not_asked(self):
        self.assertIsNone(local.Images(self.tmp / "img", None).resolve(f"{self.base}/pic.png"))
        self.assertEqual(local.prefetch([f"{self.base}/pic.png"]), {})
        self.assertEqual(Server.hits, [])

    def test_a_test_server_can_be_let_in(self):
        with mock.patch.object(local, "LOCAL_PICTURES", True):
            where = local.Images(self.tmp / "img", None).resolve(f"{self.base}/pic.png")
        self.assertTrue(where and where.startswith("img/"), where)
        self.assertEqual(Server.hits, ["/pic.png"])

    def test_a_redirect_off_the_open_web_is_not_followed(self):
        with mock.patch.object(local, "public", lambda url: url.endswith("/hop")):   # (the first address taken for the web's)
            self.assertIsNone(local.Images(self.tmp / "img", None).resolve(f"{self.base}/hop"))
        self.assertNotIn("/pic.png", Server.hits)
        self.assertIn("/hop", Server.hits)


if __name__ == "__main__":
    unittest.main()
