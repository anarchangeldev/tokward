import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.slow
def test_wheel_contains_data_files(tmp_path):
    r = subprocess.run(["uv", "build", "--wheel", "--out-dir", str(tmp_path)], cwd=ROOT,
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0 and any(s in r.stderr.lower() for s in (
            "failed to fetch", "dns error", "network", "could not connect", "offline")):
        pytest.skip(f"uv build needs network access for the build backend: {r.stderr[-300:]}")
    assert r.returncode == 0, r.stderr
    [wheel] = tmp_path.glob("*.whl")
    names = set(zipfile.ZipFile(wheel).namelist())
    assert "tokward/data/git-credential-tok" in names
    assert "tokward/data/tok_guard.py" in names
    topics = {p.name for p in (ROOT / "src/tokward/data/explain").glob("*.md")}
    assert topics and all(f"tokward/data/explain/{n}" in names for n in topics)
    src = ROOT / "src"
    builtin = {str(p.relative_to(src)) for p in (src / "tokward" / "builtin").rglob("*.py")}
    assert builtin and builtin <= names
