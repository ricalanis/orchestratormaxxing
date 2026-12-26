import hashlib
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "dashboard/outline/web"


def valid(web):
    html = (web / "index.html").read_text()
    for name in ("outline.js", "outline.css"):
        digest = hashlib.sha256((web / name).read_bytes()).hexdigest()[:16]
        assert f"/m/{name}?v={digest}" in html


def test_asset_stamps():
    valid(WEB)


def test_unstamped_asset_fails(tmp_path):
    import pytest
    for name in ("index.html", "outline.js", "outline.css"):
        (tmp_path / name).write_bytes((WEB / name).read_bytes())
    (tmp_path / "outline.js").write_text("// changed")
    with pytest.raises(AssertionError):
        valid(tmp_path)
