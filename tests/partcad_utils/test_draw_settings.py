#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a drawing of a result may hold, make and write: read where the settings are read, and a bad value said once.

Review N6: 'PC_DRAW_MAX_MEMORY=1e30' reached the drawing process's 'setrlimit'
and stopped it with an OverflowError, and a value that was no number fell back
to the default without a word.
"""

import logging
import os
import sys

import pytest

import partcad
from partcad_utils import logging as pc_logging
from partcad_utils import user_config as user_config_module
from partcad_utils.user_config import MOST_SETTING, UserConfig

SETTINGS = (
    ("drawMaxMemory", "PC_DRAW_MAX_MEMORY", "draw_max_memory", user_config_module.DRAW_MAX_MEMORY),
    ("drawMaxTriangles", "PC_DRAW_MAX_TRIANGLES", "draw_max_triangles", user_config_module.DRAW_MAX_TRIANGLES),
    ("drawMaxSize", "PC_DRAW_MAX_SIZE", "draw_max_size", user_config_module.DRAW_MAX_SIZE),
    ("drawMaxOverdraw", "PC_DRAW_MAX_OVERDRAW", "draw_max_overdraw", user_config_module.DRAW_MAX_OVERDRAW),
    ("drawMaxWork", "PC_DRAW_MAX_WORK", "draw_max_work", user_config_module.DRAW_MAX_WORK),
    ("resultMaxSize", "PC_RESULT_MAX_SIZE", "result_max_size", user_config_module.RESULT_MAX_SIZE),
    ("exportMaxSize", "PC_EXPORT_MAX_SIZE", "export_max_size", user_config_module.EXPORT_MAX_SIZE),
)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for _name, variable, _attribute, _default in SETTINGS:
        monkeypatch.delenv(variable, raising=False)
    (tmp_path / ".partcad").mkdir()
    return tmp_path


@pytest.mark.parametrize("name, variable, attribute, default", SETTINGS)
def test_a_number_past_what_a_machine_can_hold_is_capped_and_said_once(
    home, partcad_warnings, monkeypatch, name, variable, attribute, default
):
    monkeypatch.setenv(variable, "1e30")
    UserConfig()
    config = UserConfig()
    assert getattr(config, attribute) == MOST_SETTING
    assert partcad_warnings == [
        "The '%s' setting (%s) is 1e+30, more than PartCAD can use; 1.13e+15 is used instead" % (name, variable)
    ]


@pytest.mark.parametrize("name, variable, attribute, default", SETTINGS)
@pytest.mark.parametrize("value", ["lots", "0", "-3", "2.5", "nan", "inf"])
def test_a_value_that_is_no_whole_number_above_nought_is_the_default_and_said(
    home, partcad_warnings, monkeypatch, name, variable, attribute, default, value
):
    monkeypatch.setenv(variable, value)
    assert getattr(UserConfig(), attribute) == default
    assert partcad_warnings == [
        "The '%s' setting (%s) is %r, which is no whole number above nought; %d is used instead"
        % (name, variable, value, default)
    ]


@pytest.mark.parametrize("name, variable, attribute, default", SETTINGS)
def test_a_value_in_range_is_taken_as_it_is_and_nothing_said(
    home, partcad_warnings, monkeypatch, name, variable, attribute, default
):
    monkeypatch.setenv(variable, "12345")
    assert getattr(UserConfig(), attribute) == 12345
    (home / ".partcad" / "config.yaml").write_text("%s: 2e9\n" % name)
    monkeypatch.delenv(variable)
    assert getattr(UserConfig(), attribute) == 2_000_000_000
    assert partcad_warnings == []


def test_a_drawing_handed_a_bound_past_any_machine_caps_it_and_still_bounds_its_address_space():
    sys.path.insert(0, os.path.join(os.path.dirname(partcad.__file__), "wrappers"))
    import draw_bound

    resource = pytest.importorskip("resource")
    if not hasattr(resource, "RLIMIT_AS"):
        pytest.skip("no address-space limit on this platform")
    before = resource.getrlimit(resource.RLIMIT_AS)
    try:
        # Past what 'setrlimit' takes: capped, and no OverflowError.
        draw_bound.configure({"memory": 10**30, "triangles": 10**40}, address_limit=True)
        assert draw_bound.limits["memory"] == draw_bound.MOST == MOST_SETTING
        assert draw_bound.limits["triangles"] == draw_bound.MOST
    finally:
        resource.setrlimit(resource.RLIMIT_AS, before)
        draw_bound.configure()


# --- What each platform enforces, said (review N12) ---------------------------------


def _draw_bound():
    sys.path.insert(0, os.path.join(os.path.dirname(partcad.__file__), "wrappers"))
    import draw_bound

    return draw_bound


@pytest.mark.parametrize("platform, why", [("darwin", "macOS does not enforce one"), ("win32", "Windows has none")])
def test_where_the_address_space_cannot_be_bounded_the_drawing_says_why(monkeypatch, platform, why):
    draw_bound = _draw_bound()
    monkeypatch.setattr(draw_bound.sys, "platform", platform)
    if platform == "win32":
        monkeypatch.setattr(draw_bound, "resource", None)
    draw_bound.configure(None, address_limit=True)
    try:
        assert draw_bound.unbounded == (
            "A drawing of a result cannot bound the address space it takes on this machine (%s): what it holds is "
            "checked as it draws, against the 'drawMaxMemory' setting (PC_DRAW_MAX_MEMORY)" % why
        )
    finally:
        draw_bound.configure()
    # Not asked to bound it, it says nothing.
    assert draw_bound.unbounded is None


def test_the_daemon_says_it_once_whatever_the_number_of_drawings(monkeypatch):
    import logging

    from partcad import cae
    from partcad_utils import logging as pc_logging

    monkeypatch.setattr(pc_logging, "_said_once", set())
    monkeypatch.setattr(pc_logging, "_held", {})
    monkeypatch.setattr(pc_logging, "_said_texts", set())
    monkeypatch.setattr(pc_logging, "_heard_texts", set())
    said = []

    class Collect(logging.Handler):
        def emit(self, record):
            said.append(record.getMessage())

    logger = logging.getLogger("partcad")
    level = logger.level
    logger.setLevel(logging.DEBUG)
    handler = Collect()
    logger.addHandler(handler)
    sentence = (
        "A drawing of a result cannot bound the address space it takes on this machine (macOS does not enforce "
        "one): what it holds is checked as it draws"
    )
    try:
        for _ in range(3):
            cae.held_prepared({"success": True, "prepared": {"unbounded": sentence}})
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)
    assert [text for text in said if "address space" in text] == [sentence]


def test_on_windows_what_a_drawing_holds_is_its_working_set(monkeypatch):
    draw_bound = _draw_bound()
    monkeypatch.setattr(draw_bound.sys, "platform", "win32")
    monkeypatch.setattr(draw_bound, "_working_set", lambda: 123456789)
    real_open = open

    def no_proc(path, *args, **kwargs):
        if str(path).startswith("/proc/"):
            raise OSError("no /proc here")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr("builtins.open", no_proc)
    assert draw_bound.held() == 123456789


def test_the_drawing_s_defaults_are_the_settings_defaults():
    """'draw_bound.SETTINGS' is the sandbox's twin of these settings, which cannot import 'partcad_utils'."""
    draw_bound = _draw_bound()
    twins = {
        "memory": ("drawMaxMemory", "PC_DRAW_MAX_MEMORY", user_config_module.DRAW_MAX_MEMORY),
        "triangles": ("drawMaxTriangles", "PC_DRAW_MAX_TRIANGLES", user_config_module.DRAW_MAX_TRIANGLES),
        "bytes": ("drawMaxSize", "PC_DRAW_MAX_SIZE", user_config_module.DRAW_MAX_SIZE),
        "overdraw": ("drawMaxOverdraw", "PC_DRAW_MAX_OVERDRAW", user_config_module.DRAW_MAX_OVERDRAW),
        "work": ("drawMaxWork", "PC_DRAW_MAX_WORK", user_config_module.DRAW_MAX_WORK),
    }
    assert draw_bound.SETTINGS == twins
    assert draw_bound.MOST == MOST_SETTING
    from partcad import cae

    class Config:
        pass

    ctx = type("Ctx", (), {"user_config": Config()})()
    assert cae.draw_limits(ctx) == {name: default for name, (_s, _v, default) in twins.items()}


def test_a_bad_setting_both_ends_read_is_said_once_on_the_first_command(home, partcad_warnings, monkeypatch):
    """Review R6 of the N re-check: the client and the daemon each read the settings and each said a bad one, and
    the client heard the daemon's, forwarded - twice on the first command. Either order, it is said once."""
    from partcad_utils import logging_remote_client

    monkeypatch.setenv("PC_DRAW_MAX_MEMORY", "lots")
    UserConfig()  # the client's reading, said
    sentence = partcad_warnings[0]
    logging_remote_client._replay(logging.WARNING, sentence, None)  # the daemon's, forwarded
    assert partcad_warnings == [sentence]

    # The daemon first: its line is heard, and the client's own reading says nothing more.
    monkeypatch.setattr(pc_logging, "_said_once", set())
    monkeypatch.setattr(pc_logging, "_said_texts", set())
    monkeypatch.setattr(pc_logging, "_heard_texts", set())
    partcad_warnings.clear()
    logging_remote_client._replay(logging.WARNING, sentence, None)
    UserConfig()
    assert partcad_warnings == [sentence]

    # Anything else forwarded is said as it comes, as often as it comes.
    partcad_warnings.clear()
    logging_remote_client._replay(logging.WARNING, "something the daemon says", None)
    logging_remote_client._replay(logging.ERROR, sentence, None)
    assert partcad_warnings == ["something the daemon says", sentence]
