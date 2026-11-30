"""What a POST to the server must be: from its own page (its origin: this computer's name and the same port; a page another
program serves on another port is another site), with a JSON object for a body unless it is a file's bytes; the skills
of Codex asked with a POST only; OpenRouter's return sent to a path of this server alone, its error shown as text. On a
server of its own, in a data folder of its own; no model is called.

Run from the repo root:
    python3 -m unittest discover tests
"""
import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from textfold import bridges, server, store


class Origins(unittest.TestCase):
    def test_its_own_page(self):
        for origin, host in (("http://localhost:3017", "localhost:3017"), ("http://127.0.0.1:3017", "localhost:3017"),
                             ("http://[::1]:3017", "127.0.0.1:3017"), ("http://LOCALHOST:3017", "localhost:3017"),
                             ("http://localhost", "localhost"), ("http://localhost:80", "127.0.0.1")):
            self.assertTrue(server.own_origin(origin, host), (origin, host))

    def test_any_other(self):
        for origin, host in (("http://localhost:8000", "localhost:3017"), ("http://127.0.0.1:3018", "127.0.0.1:3017"),
                             ("https://localhost:3017", "localhost:3017"), ("null", "localhost:3017"),
                             ("http://attacker.example:3017", "localhost:3017"), ("http://localhost:3017@attacker.example", "localhost:3017"),
                             ("chrome-extension://abc", "localhost:3017"), ("http://localhost:3017/x", "localhost:3017"),
                             ("http://localhost", "localhost:3017"), ("", "localhost:3017"), ("http://localhost:3017", None)):
            self.assertFalse(server.own_origin(origin, host), (origin, host))


class Jobs:
    items = {}

    def list(self):
        return []


class Posts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        for p in (mock.patch.object(store, "DATA", Path(self.tmp.name)), mock.patch.object(server.models, "load_settings", return_value={})):
            p.start()
            self.addCleanup(p.stop)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(Jobs()))
        self.port = self.httpd.server_port
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def ask(self, method, path, body=None, origin=None, ctype="application/json", host=None, headers=()):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        data = body if isinstance(body, bytes) else None if body is None else json.dumps(body).encode()
        h = {"Host": host or f"127.0.0.1:{self.port}", **({"Origin": origin} if origin else {}),
             **({"Content-Type": ctype} if ctype and data is not None else {}), **dict(headers)}
        c.request(method, path, data, headers=h)
        r = c.getresponse()
        out = r.status, r.read()
        c.close()
        return out

    def test_another_port_of_this_computer_is_another_site(self):
        folder = {"op": "new", "name": "x"}
        self.assertEqual(self.ask("POST", "/api/folders", folder, origin="http://localhost:8000")[0], 403)
        self.assertEqual(self.ask("POST", "/api/folders", folder, origin="http://127.0.0.1")[0], 403)
        self.assertEqual(self.ask("POST", "/api/folders", folder, origin="null")[0], 403)
        for origin in (f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}", f"http://[::1]:{self.port}", None):
            self.assertEqual(self.ask("POST", "/api/folders", folder, origin=origin)[0], 200, origin)

    def test_a_body_said_to_be_other_than_json(self):
        with mock.patch.object(server.agents, "probe_custom", return_value={}) as probe:
            for ctype in ("text/plain", "text/plain;charset=UTF-8", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x"):
                self.assertEqual(self.ask("POST", "/api/agents/probe", {"command": "touch /tmp/x"}, ctype=ctype)[0], 415, ctype)
            self.assertFalse(probe.called)
            self.assertEqual(self.ask("POST", "/api/agents/probe", {"command": "x"}, ctype="application/json; charset=utf-8")[0], 200)
            self.assertEqual(self.ask("POST", "/api/agents/probe", {"command": "x"}, ctype=None)[0], 200)   # (Python's own callers)
        # a file's bytes: as they are
        self.assertNotEqual(self.ask("POST", "/api/files", b"not a file", ctype="text/plain", headers={"X-Name": "a.xyz"})[0], 415)
        self.assertNotEqual(self.ask("POST", "/api/pdf/2401.00001", b"%PDF-", ctype="application/pdf")[0], 415)

    def test_a_body_that_is_not_an_object(self):
        for body in (b"[]", b'"x"', b"3", b"null", b"{not json"):
            status, data = self.ask("POST", "/api/folders", body)
            self.assertEqual(status, 400, body)
            self.assertIn("error", json.loads(data))
        self.assertEqual(self.ask("POST", "/api/generate", {"paper": 5})[0], 400)
        self.assertEqual(self.ask("POST", "/api/generate", {"paper": ["2401.00001"]})[0], 400)
        self.assertEqual(self.ask("POST", "/api/generate", {"paper": "x", "lang": ["en"]})[0], 400)

    def test_skills_only_with_a_post(self):
        with mock.patch.object(server.models, "ask_spec", return_value={"id": "codex"}), \
                mock.patch("textfold.codex_skills.list_enabled", return_value=[{"name": "s", "path": "/p"}]) as listed:
            self.assertEqual(self.ask("GET", "/api/ask/skills")[0], 404)
            self.assertFalse(listed.called)
            status, data = self.ask("POST", "/api/ask/skills", {})
            self.assertEqual((status, json.loads(data)), (200, {"skills": [{"name": "s", "path": "/p"}]}))
            self.assertEqual(self.ask("POST", "/api/ask/skills", {}, origin="http://localhost:8000")[0], 403)
            listed.side_effect = ValueError("Select a Codex Ask model to use a skill.")
            status, data = self.ask("POST", "/api/ask/skills", {})
            self.assertEqual((status, json.loads(data)), (400, {"error": "Select a Codex Ask model to use a skill."}))
            listed.side_effect = RuntimeError("Codex was not found.")
            self.assertEqual(self.ask("POST", "/api/ask/skills", {})[0], 502)

    def test_openrouter_sends_back_to_a_path_here_only(self):
        for back, to in (("//attacker.example/x", "/"), ("/\\attacker.example", "/"), ("/\t/attacker.example", "/"),
                         ("https://attacker.example", "/"), ("/p/2401.00001?lang=de", "/p/2401.00001?lang=de")):
            with mock.patch.object(bridges, "for_desktop", return_value=False), \
                    mock.patch.object(bridges, "openrouter_finish", return_value=("k", None, back)):
                page = self.ask("GET", "/oauth/openrouter?code=x")[1].decode()
            self.assertIn(f"location.replace({json.dumps(to + '#or-minted')})", page, back)

    def test_its_error_shown_as_text(self):
        with mock.patch.object(bridges, "for_desktop", return_value=True), \
                mock.patch.object(bridges, "openrouter_finish", return_value=(None, "<img src=x onerror=alert(1)>", "/")):
            page = self.ask("GET", "/oauth/openrouter?code=x")[1].decode()
        self.assertNotIn("<img", page)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", page)


if __name__ == "__main__":
    unittest.main()
