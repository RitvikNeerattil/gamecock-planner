import subprocess
import sys

from tools import scan_history

# Split, so that a scan of this repository does not find them.
PLANTED = {
    "email": "someone" + "@" + "example.org",
    "phone": "803-555" + "-0100",
    "social security number": "000-12" + "-3456",
    "student id": "Z" + "12345678",
    "street": "12 Old Example" + " Way",
    "also": "Testina" + " Placeholder",
}


def test_it_finds_what_an_earlier_version_of_a_file_held(tmp_path, monkeypatch, capsys):
    def git(*arguments):
        identity = ["-c", "user.name=Test", "-c", "user.email=test"]
        subprocess.run(["git", *identity, *arguments], cwd=tmp_path, check=True)  # noqa: S603, S607

    git("init", "--quiet")
    for content in ("\n".join(PLANTED.values()), "nothing here"):
        (tmp_path / "notes.txt").write_text(content, encoding="utf-8")
        git("add", ".")
        git("commit", "--quiet", "--message", "notes")
    monkeypatch.setattr(sys, "argv", ["scan", str(tmp_path), "--also", "testina \\w+"])
    scan_history.main()
    printed = capsys.readouterr().out
    assert "2 file versions" in printed
    for kind, value in PLANTED.items():
        assert f"\n{kind}: 1\n  {value}  in 1: notes.txt" in printed
    assert "\nlocal path: 0\n" in printed
