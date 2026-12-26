"""Stamp the fixed /m assets. Run after changing JS or CSS."""
import hashlib
from pathlib import Path
import re


def stamp(web):
    index = web / "index.html"
    text = index.read_text()
    for name in ("outline.js", "outline.css"):
        digest = hashlib.sha256((web / name).read_bytes()).hexdigest()[:16]
        text = re.sub(r"/m/" + re.escape(name) + r"(?:\?v=[a-f0-9]+)?", "/m/" + name + "?v=" + digest, text)
    index.write_text(text)


if __name__ == "__main__":
    stamp(Path(__file__).resolve().parents[1] / "dashboard/outline/web")
