"""Explicit Codex skills for Ask.

Listing the skills means starting Codex's app-server (seconds), so the list is kept in memory, per Codex: the / menu
gets it at once, and one older than TTL is still given while a fresh one is looked up behind it (one lookup at a time:
those that come meanwhile wait for it). A question with a skill checks the pick against that list, and lists again,
in the connection it already has, only when the pick is not in it (a skill installed since)."""
import contextlib
import json
import queue
import subprocess
import threading
import time
from pathlib import Path

from . import agents


@contextlib.contextmanager
def connection(spec, timeout):
    if spec.get("runtime") == "codex":
        path = agents.path_of("codex")
        cmd = agents.argv(path) if path else None
    elif spec.get("runtime") == "custom" and spec.get("protocol") == "codex":
        found = agents.command_of(spec["command"])
        cmd = found[0] if found else None
    else:
        raise ValueError("Select a Codex Ask model to use a skill.")
    if not cmd:
        raise RuntimeError("Codex was not found.")
    # (its stderr to a file, as run_codex's: Codex can panic writing to a full pipe; read by a handle of its own, so
    # what it says when it fails is in the error)
    with agents.scratch() as cwd, agents.scratch() as logs, open(Path(logs) / "stderr.txt", "wb") as err:
        proc = subprocess.Popen([*cmd, *agents.CODEX_LEAN, "app-server"], cwd=cwd, env=agents.child_env(),
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                encoding="utf-8", errors="replace", start_new_session=not agents.WIN)
        lines = queue.Queue()

        def read():
            try:
                for line in proc.stdout:
                    lines.put(line)
            finally:
                lines.put(None)

        def said(text):
            try:
                tail = " ".join((Path(logs) / "stderr.txt").read_text(encoding="utf-8", errors="replace").split())[-300:]
            except OSError:
                tail = ""
            return RuntimeError(f"{text}: {tail}" if tail else f"{text}.")

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        deadline = time.monotonic() + timeout

        def send(message):
            try:
                proc.stdin.write(json.dumps(message) + "\n")
                proc.stdin.flush()
            except OSError:   # (it has ended: what it said is the reason)
                raise said("Codex closed the skill connection") from None

        def receive():
            while time.monotonic() < deadline:
                try:
                    line = lines.get(timeout=min(1, max(.01, deadline - time.monotonic())))
                except queue.Empty:
                    continue
                if line is None:
                    if proc.poll() is None:   # (a moment for its last words to reach the file)
                        time.sleep(.2)
                    raise said("Codex closed the skill connection")
                try:
                    message = json.loads(line)
                except ValueError:   # (a line of its own that is not the protocol's: a warning, a log line)
                    continue
                if not isinstance(message, dict):
                    continue
                if "method" in message and "id" in message:
                    send({"id": message["id"], "error": {"code": -32601, "message": "Unsupported by TextFold Ask"}})
                    continue
                return message
            raise said("Codex skill request timed out")

        def request(number, method, params):
            send({"id": number, "method": method, "params": params})
            while True:
                reply = receive()
                if reply.get("id") == number:
                    if "error" in reply:
                        raise RuntimeError(str((reply["error"] or {}).get("message") or reply["error"]))
                    return reply.get("result") or {}

        try:
            request(1, "initialize", {"clientInfo": {"name": "textfold", "version": "1"}})
            send({"method": "initialized"})
            yield cwd, request, receive
        finally:
            try:   # (a pipe it already closed: its tree is ended all the same)
                proc.stdin.close()
            except OSError:
                pass
            proc.stdin = None
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                agents._end_tree(proc)
            reader.join(timeout=1)
            proc.stdout.close()


TTL = 300   # seconds a listing is given as it is; older, it is still given, and looked up again behind it
_lock = threading.Lock()
_cache = {}     # Codex (its runtime, and the command of a custom one) -> (when it was listed, its skills)
_loading = {}   # Codex -> the lookup under way: {"done": Event, "skills" | "error"}


def _key(spec):
    return spec.get("runtime"), spec.get("command")


def forget():
    """The kept lists dropped (tests; a Codex set up again)."""
    with _lock:
        _cache.clear()


def catalog(request, cwd, reload=True):
    data = request(2, "skills/list", {"cwds": [cwd], "forceReload": reload}).get("data") or []
    return [{k: skill.get(k) for k in ("name", "description", "path")}
            for entry in data if isinstance(entry, dict) for skill in entry.get("skills") or []
            if isinstance(skill, dict) and skill.get("enabled") and skill.get("name")]


def _keep(spec, skills):
    with _lock:
        _cache[_key(spec)] = (time.monotonic(), skills)


def _load(spec):
    """Listed afresh: one lookup per Codex at a time, those asking meanwhile given what it finds."""
    key = _key(spec)
    with _lock:
        job = _loading.get(key)
        mine = job is None
        if mine:
            job = _loading[key] = {"done": threading.Event()}
    if not mine:
        if not job["done"].wait(60):
            raise RuntimeError("Codex skill request timed out")
        if "error" in job:
            raise job["error"]
        return list(job["skills"])
    try:
        with connection(spec, 45) as (cwd, request, _):
            job["skills"] = catalog(request, cwd)
        _keep(spec, job["skills"])
        return list(job["skills"])
    except Exception as e:
        job["error"] = e
        raise
    finally:
        with _lock:
            _loading.pop(key, None)
        job["done"].set()


def _behind(spec):
    with _lock:
        if _key(spec) in _loading:
            return

    def run():
        try:
            _load(spec)
        except Exception:   # (the list kept is given until a lookup works)
            pass
    threading.Thread(target=run, daemon=True).start()


def cached(spec):
    """The skills kept for this Codex, or None; an old list is looked up again behind it."""
    with _lock:
        hit = _cache.get(_key(spec))
    if hit is None:
        return None
    if time.monotonic() - hit[0] > TTL:
        _behind(spec)
    return list(hit[1])


def list_enabled(spec, refresh=False):
    kept = None if refresh else cached(spec)
    return kept if kept is not None else _load(spec)


def _pick(skills, selected):
    return [s for s in skills if s["name"] == selected["name"]
            and (not selected.get("path") or s["path"] == selected["path"])]


def answer(spec, prompt, schema, system, timeout):
    selected = spec["skill"]
    kept = cached(spec)
    matches = _pick(kept, selected) if kept is not None else []
    with connection(spec, timeout) as (cwd, request, receive):
        if len(matches) != 1:   # (not in the list kept, or none kept: listed afresh, in this connection)
            skills = catalog(request, cwd)
            _keep(spec, skills)
            matches = _pick(skills, selected)
        if len(matches) != 1:
            raise ValueError("Skill is unavailable or ambiguous. Choose it again from the / menu.")
        skill = matches[0]
        thread = request(3, "thread/start", {"cwd": cwd, "model": spec["model"], "ephemeral": True,
                         "approvalPolicy": "never", "sandbox": "read-only", "developerInstructions": system,
                         "config": {"web_search": "live" if spec.get("tools") else "disabled"}})["thread"]["id"]
        params = {"threadId": thread, "outputSchema": agents._strict(schema), "input": [
            {"type": "text", "text": "$" + skill["name"] + "\n" + prompt},
            {"type": "skill", "name": skill["name"], "path": skill["path"]}]}
        # off is "none", as run_codex has it; a model that refuses "none" runs at "low"
        levels = ["none", "low"] if spec.get("effort") == "off" else [spec.get("effort")]
        for n, level in enumerate(levels):
            try:
                return _turn(request, receive, thread, {**params, **({"effort": level} if level else {})}, 4 + n, schema)
            except RuntimeError as e:
                from .llm import level_refused
                if n + 1 == len(levels) or not level_refused(e):
                    raise


def _turn(request, receive, thread, params, number, schema):
    turn = request(number, "turn/start", params)["turn"]["id"]
    answer_text = ""
    while True:
        event = receive()
        data = event.get("params") or {}
        if not isinstance(data, dict) or data.get("threadId") != thread:
            continue
        if event.get("method") == "item/completed" and data.get("turnId") == turn:
            item = data.get("item") or {}
            if item.get("type") == "agentMessage" and item.get("phase") != "commentary":
                answer_text = item.get("text") or ""
        if event.get("method") == "turn/completed" and (data.get("turn") or {}).get("id") == turn:
            final = data["turn"]
            if final.get("status") != "completed":
                raise RuntimeError((final.get("error") or {}).get("message") or final.get("status") or "the turn failed")
            return agents.parse_json(answer_text, schema)
