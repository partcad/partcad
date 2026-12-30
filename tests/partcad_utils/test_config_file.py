#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Writing the user's configuration file back (`partcad_utils.config_file`)."""

import os
import stat
import sys

import pytest

from partcad_utils import config_file


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def _config(home):
    return home / ".partcad" / "config.yaml"


def test_a_change_keeps_what_else_the_file_says(home):
    path = _config(home)
    path.parent.mkdir()
    path.write_text("# mine\noffline: true  # sic\nthreadsMax: 4\n", encoding="utf-8")

    yaml, config = config_file.load()
    config["threadsMax"] = 8
    assert config_file.save(yaml, config) == str(path)

    text = path.read_text(encoding="utf-8")
    assert "# mine" in text and "# sic" in text
    assert "threadsMax: 8" in text
    assert os.listdir(path.parent) == ["config.yaml"], "no temporary file is left behind"


def test_a_file_whose_lines_end_as_windows_ends_them_gains_no_blank_lines(home):
    """A comment kept its "\\r", and text mode on Windows wrote "\\r\\r\\n" for it: a blank line more with each change."""
    path = _config(home)
    path.parent.mkdir()
    path.write_bytes(b"# mine\r\noffline: true  # sic\r\nthreadsMax: 4\r\n")

    for threads in (8, 16):
        yaml, config = config_file.load()
        config["threadsMax"] = threads
        config_file.save(yaml, config)

    # Every line ends as this platform ends one, and once: not some of them as the file did.
    lines = [b"# mine", b"offline: true  # sic", b"threadsMax: 16", b""]
    assert path.read_bytes() == os.linesep.encode().join(lines)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_the_file_stays_private(home):
    """`pc login` keeps credentials in it, written 0600; a later setter must not
    publish a copy that the umask made readable to everybody."""
    path = _config(home)
    path.parent.mkdir()
    path.write_text("telemetry:\n  type: sentry\n", encoding="utf-8")
    os.chmod(path, 0o600)
    previous = os.umask(0o022)
    try:
        yaml, config = config_file.load()
        config["telemetry"]["type"] = "none"
        config_file.save(yaml, config)
    finally:
        os.umask(previous)

    assert stat.S_IMODE(os.stat(path).st_mode) & 0o077 == 0


def test_a_failed_write_leaves_the_file_and_no_temporary(home, monkeypatch):
    path = _config(home)
    path.parent.mkdir()
    path.write_text("threadsMax: 4\n", encoding="utf-8")
    yaml, config = config_file.load()

    def broken(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(yaml, "dump", broken)
    with pytest.raises(RuntimeError, match="disk full"):
        config_file.save(yaml, config)

    assert path.read_text(encoding="utf-8") == "threadsMax: 4\n"
    assert os.listdir(path.parent) == ["config.yaml"]


def test_each_save_has_a_temporary_file_of_its_own(home, monkeypatch):
    """Two setters at once each publish their own complete file, never one
    another's half-written one through a shared name."""
    path = _config(home)
    path.parent.mkdir()
    seen = []
    real = os.replace

    def replace(src, dst):
        seen.append(src)
        real(src, dst)

    monkeypatch.setattr(config_file.os, "replace", replace)
    for value in (1, 2):
        yaml, config = config_file.load()
        config["threadsMax"] = value
        config_file.save(yaml, config)

    assert len(set(seen)) == 2
    assert all(os.path.dirname(name) == str(path.parent) for name in seen)
