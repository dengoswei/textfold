"""The jobs as requests come in at once: the same generation asked for by many requests together is one job, the list
read while jobs are added does not fail, and jobs finished more than ten minutes ago (no longer listed) are let go. No
job runs: the queues are not worked.

Run from the repo root:
    python3 -m unittest discover tests
"""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from textfold import server, store


class Jobs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        for p in (mock.patch.object(store, "DATA", Path(self.tmp.name)), mock.patch.object(server.Jobs, "work", lambda self: None),
                  mock.patch.object(server.Jobs, "work_engine", lambda self: None), mock.patch.object(store, "resolve", lambda ref: ref)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        self.jobs = server.Jobs()

    def at_once(self, fn, n=24):
        go, out, errors = threading.Barrier(n), [], []

        def one(i):
            go.wait()
            try:
                out.append(fn(i))
            except Exception as e:
                errors.append(e)
        threads = [threading.Thread(target=one, args=(i,)) for i in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        return out

    def test_the_same_request_at_once_is_one_job(self):
        same = server.Jobs._same   # (slowed: the time between looking for the job and making it, wider)
        with mock.patch.object(server.Jobs, "_same", lambda self, **kw: (same(self, **kw), time.sleep(0.005))[0]):
            got = self.at_once(lambda i: self.jobs.submit("2401.00001", "de", False))
        self.assertEqual(len({j["id"] for j in got}), 1)
        self.assertEqual(len(self.jobs.items), 1)

    def test_listed_while_jobs_come_in(self):
        def one(i):
            if i % 2:
                for k in range(50):
                    self.jobs.submit(f"2401.{i:03d}{k:02d}", "de", False)
            else:
                for _ in range(50):
                    self.jobs.list()
                    self.jobs._same(kind="convert", pid="x")
        self.at_once(one, 12)

    def test_finished_long_ago_let_go(self):
        old = self.jobs.submit("2401.00001", "de", False)
        recent = self.jobs.submit("2401.00002", "de", False)
        running = self.jobs.submit("2401.00003", "de", False)
        old.update(status="done", finished=time.time() - 700)
        recent.update(status="error", finished=time.time() - 60)
        running.update(status="running")
        new = self.jobs.submit("2401.00004", "de", False)
        self.assertEqual(set(self.jobs.items), {recent["id"], running["id"], new["id"]})
        self.assertNotIn(old["id"], self.jobs.stops)
        self.assertEqual({j["id"] for j in self.jobs.list()}, {recent["id"], running["id"], new["id"]})


if __name__ == "__main__":
    unittest.main()
