"""Read-only SHA256 helper for upstream RefMod loader."""
from contextlib import contextmanager
import hashlib
@contextmanager
def fresh_digests():
    yield
def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()
