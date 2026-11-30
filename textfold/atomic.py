"""Files written whole or not at all: a unique temporary file beside the target, flushed to disk, then moved over it.
Two writers never share a temporary name, and a crash leaves the old file or the new one, never half of either."""
import json
import os
import tempfile
from pathlib import Path

from ._storage_layout import replace_file

_UMASK = os.umask(0)   # (read once, at import: setting it is process-wide, and threads would race on it later)
os.umask(_UMASK)


def write_bytes(path, data, mode=None):
    """(mode: the file's permissions from the start, e.g. 0o600 for one that holds keys; else the umask's)"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        if mode is not None:
            try:
                os.chmod(temp, mode)
            except OSError:
                pass
        else:   # (mkstemp makes it 0600: the file gets the permissions a plain write would have given it)
            try:
                os.chmod(temp, 0o666 & ~_UMASK)
            except OSError:
                pass
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        replace_file(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def write_text(path, text, mode=None, encoding="utf-8"):
    write_bytes(path, text.encode(encoding), mode)


def write_json(path, data, mode=None, **dumps):
    write_text(path, json.dumps(data, ensure_ascii=False, **dumps), mode)
