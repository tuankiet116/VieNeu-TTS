"""What broke the installation on another computer: a .bat that cmd.exe could not read."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BAT = ROOT / "TuanKiet x VieNeu.bat"


def test_bat_is_ascii_with_crlf():
    data = BAT.read_bytes()
    assert data.isascii()
    assert data.count(b"\n") == data.count(b"\r\n")


def test_git_stores_the_bat_as_it_is():
    out = subprocess.run(["git", "check-attr", "text", "--", BAT.name], cwd=ROOT, capture_output=True, text=True)
    if out.returncode == 0:
        assert out.stdout.strip().endswith("unset")


def test_powershell_files_have_a_bom():
    for f in (ROOT / "apps" / "windows").glob("*.ps1"):
        assert f.read_bytes().startswith(b"\xef\xbb\xbf"), f.name       # else Windows PowerShell 5 reads them as ANSI


def test_every_message_file_exists():
    for line in BAT.read_text(encoding="ascii").splitlines():
        if line.startswith("type "):
            assert (ROOT / line.split('"')[1].replace("\\", "/")).is_file(), line
