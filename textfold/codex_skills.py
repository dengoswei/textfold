"""Explicit Codex skills for Ask. Discovery and invocation use the same agent and scratch cwd."""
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


def catalog(request, cwd):
    data = request(2, "skills/list", {"cwds": [cwd], "forceReload": True}).get("data") or []
    return [{k: skill.get(k) for k in ("name", "description", "path")}
            for entry in data if isinstance(entry, dict) for skill in entry.get("skills") or []
            if isinstance(skill, dict) and skill.get("enabled") and skill.get("name")]


def list_enabled(spec):
    with connection(spec, 45) as (cwd, request, _):
        return catalog(request, cwd)


def answer(spec, prompt, schema, system, timeout):
    with connection(spec, timeout) as (cwd, request, receive):
        selected = spec["skill"]
        matches = [s for s in catalog(request, cwd) if s["name"] == selected["name"]
                   and (not selected.get("path") or s["path"] == selected["path"])]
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
