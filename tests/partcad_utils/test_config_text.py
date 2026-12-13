#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Reading the user's configuration file, whatever encoding it was written in (`user_config.read_config_text`).

PartCAD writes it as UTF-8, and older versions wrote it in the locale's encoding,
which on Windows is a code page. Both have to read. Kept apart from the rest of
the encoding tests, which need the CAD kernel in this process, so that these run
on every interpreter PartCAD supports -- Python 3.15 among them, where UTF-8 mode
is on by default and the CAD stack cannot be installed.
"""

import locale

import pytest

from partcad_utils import user_config


def test_a_configuration_file_is_read_as_utf_8(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_bytes(("cacheDir: C:\\Users\\Иван\\cache\n").encode("utf-8"))

    assert user_config.read_config_text(path) == "cacheDir: C:\\Users\\Иван\\cache\n"


def test_a_configuration_file_an_older_version_wrote_in_the_locales_encoding_still_reads(tmp_path, monkeypatch):
    """What older versions wrote on a Windows set up for Cyrillic is not thrown away."""
    path = tmp_path / "config.yaml"
    path.write_bytes(("cacheDir: C:\\Users\\Иван\\cache\n").encode("cp1251"))
    # Both spellings of "the locale's encoding": 'getencoding' where there is
    # one (3.11 and newer), 'getpreferredencoding' below that.
    monkeypatch.setattr(locale, "getencoding", lambda: "cp1251", raising=False)
    monkeypatch.setattr(locale, "getpreferredencoding", lambda do_setlocale=True: "cp1251")

    assert user_config.read_config_text(path) == "cacheDir: C:\\Users\\Иван\\cache\n"


@pytest.mark.skipif(not hasattr(locale, "getencoding"), reason="'locale.getencoding' arrived in Python 3.11")
def test_a_configuration_file_in_the_locales_encoding_still_reads_in_utf_8_mode(tmp_path, monkeypatch):
    """Python 3.15 turns UTF-8 mode on by default, where 'getpreferredencoding' says "utf-8" whatever the locale.

    Asked that, the fallback decoded as UTF-8 a second time and raised on the very
    file it is there for, so the locale has to be asked in a way UTF-8 mode does
    not answer.
    """
    path = tmp_path / "config.yaml"
    path.write_bytes(("cacheDir: C:\\Users\\Иван\\cache\n").encode("cp1251"))
    monkeypatch.setattr(locale, "getencoding", lambda: "cp1251")
    monkeypatch.setattr(locale, "getpreferredencoding", lambda do_setlocale=True: "utf-8")

    assert user_config.read_config_text(path) == "cacheDir: C:\\Users\\Иван\\cache\n"
