#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The Qt/FreeCAD half at least loads, and wires itself up as expected.

Neither Qt nor FreeCAD is available where this suite runs, so the modules are
imported against stand-ins. That is a narrow check, but it is the one that
catches what nothing else here can: a name that only exists at import time (an
enum on the wrong class, a renamed helper, a base class that moved) and would
otherwise fail on a user's machine when the workbench is first activated.
"""

import sys
import types

import pytest


class _AutoMeta(type):
    """A class whose attributes are further classes, created on demand."""

    def __getattr__(cls, name):
        created = _auto(name)
        setattr(cls, name, created)
        return created


def _auto(name):
    return _AutoMeta(name, (object,), {"__init__": lambda self, *args, **kwargs: None})


class _Module(types.ModuleType):
    def __getattr__(self, name):
        created = _auto(name)
        setattr(self, name, created)
        return created


_GUI = "partcad_freecad.gui"


@pytest.fixture
def stub_qt(monkeypatch):
    """Import the addon's GUI modules against a ``PySide`` (and FreeCAD) stand-in.

    The GUI modules imported here hold references to the stand-ins, so they are
    removed again afterwards -- otherwise a later test that has a real Qt
    available would get these instead.
    """
    saved = {name: module for name, module in sys.modules.items() if name.startswith(_GUI)}
    for name in saved:
        del sys.modules[name]

    pyside = _Module("PySide")
    for name in ("QtCore", "QtGui", "QtWidgets"):
        setattr(pyside, name, _auto(name))
    monkeypatch.setitem(sys.modules, "PySide", pyside)
    for name in ("FreeCAD", "FreeCADGui"):
        monkeypatch.setitem(sys.modules, name, _Module(name))

    yield

    for name in [name for name in sys.modules if name.startswith(_GUI)]:
        del sys.modules[name]
    sys.modules.update(saved)


def test_the_qt_shim_imports(stub_qt):
    from partcad_freecad.gui import qt

    assert qt.QtCore is not None and qt.QtWidgets is not None


def test_every_gui_module_imports(stub_qt):
    from partcad_freecad.gui import controller, dialog, explorer, preferences, worker  # noqa: F401

    # The three names FreeCAD's addPreferencePage looks for.
    assert {"loadSettings", "saveSettings"} <= set(dir(preferences.PreferencePage))

    assert explorer.ExplorerDock.OBJECT_NAME == "PartCADExplorer"


def test_the_controller_is_a_singleton(stub_qt):
    from partcad_freecad.gui import controller

    assert controller.instance() is controller.instance()
    assert controller.instance().service is None


def test_every_command_is_registered_under_its_own_name(stub_qt):
    from partcad_freecad.gui import commands

    registered = {}
    commands.FreeCADGui.addCommand = lambda name, command: registered.__setitem__(name, command)

    commands.register()

    assert sorted(registered) == sorted(commands.COMMANDS)
    assert len(commands.COMMANDS) == len(set(commands.COMMANDS))


def test_every_command_advertises_an_icon_that_exists(stub_qt):
    import os

    from partcad_freecad.gui import commands

    for command in (commands.ShowExplorer(), commands.OpenPackage(), commands.Refresh(), commands.ImportSelected()):
        resources = command.GetResources()
        assert resources["MenuText"] and resources["ToolTip"]
        assert os.path.isfile(resources["Pixmap"]), resources["Pixmap"]


def test_a_failing_command_is_reported_before_it_propagates(stub_qt, monkeypatch):
    from partcad_freecad.gui import commands

    class Failing(commands._Command):
        def run(self):
            raise RuntimeError("no package")

    reported = []
    # Through monkeypatch: `log` is the addon's real logging module, shared with
    # every other test, not one of this fixture's stand-ins.
    monkeypatch.setattr(commands.log, "error", reported.append)

    with pytest.raises(RuntimeError):
        Failing().Activated()

    assert reported and "no package" in reported[0]


class _Widget:
    """A Qt object that does whatever it is asked, and gives back another for anything it is asked for."""

    def __init__(self, *args, **kwargs):
        pass

    def __getattr__(self, name):
        return _Widget()

    def __call__(self, *args, **kwargs):
        return _Widget()


class _LineEdit(_Widget):
    def __init__(self, *args, **kwargs):
        self._text = ""

    def setText(self, text):  # noqa: N802 - Qt's API
        self._text = text

    def text(self):
        return self._text


@pytest.fixture
def preference_page(stub_qt, monkeypatch, tmp_path):
    """The preference page on stand-in widgets, saving to a throwaway settings file.

    Returns the page, the folder the stand-in folder dialog answers with (empty
    when it is cancelled) and the warnings shown.
    """
    widgets = sys.modules["PySide"].QtWidgets
    for name in ("QWidget", "QVBoxLayout", "QHBoxLayout", "QLabel", "QPushButton"):
        setattr(widgets, name, _Widget)
    widgets.QLineEdit = _LineEdit
    chosen = {"folder": "", "asked_from": None}

    def choose(parent, title, start):
        chosen["asked_from"] = start
        return chosen["folder"]

    widgets.QFileDialog = types.SimpleNamespace(getExistingDirectory=choose)
    warnings = []
    widgets.QMessageBox = types.SimpleNamespace(warning=lambda parent, title, text: warnings.append(text))

    from partcad_freecad import settings
    from partcad_freecad.gui import preferences

    # The settings file, not FreeCAD's parameters: FreeCAD here is a stand-in.
    monkeypatch.setattr(settings, "_freecad", lambda: None)
    monkeypatch.setattr(settings, "_fallback_path", lambda: str(tmp_path / "freecad-addon.json"))
    return preferences.PreferencePage(), chosen, warnings


def test_the_preference_page_saves_an_absolute_data_folder(preference_page, tmp_path):
    from partcad_freecad import settings

    page, _, warnings = preference_page
    page.loadSettings()
    assert page.data_folder.text() == ""

    page.data_folder.setText(" %s " % (tmp_path / "data"))
    page.saveSettings()

    assert settings.service_args() == ["--internal-state-dir", str(tmp_path / "data")]
    assert warnings == []

    page.loadSettings()
    assert page.data_folder.text() == str(tmp_path / "data")


def test_the_preference_page_keeps_the_folder_when_given_a_relative_one(preference_page, tmp_path):
    from partcad_freecad import settings

    page, _, warnings = preference_page
    settings.set_internal_state_dir(str(tmp_path / "data"))

    page.data_folder.setText("relative/data")
    page.saveSettings()

    assert warnings and "not an absolute path" in warnings[0]
    assert settings.internal_state_dir() == str(tmp_path / "data")


def test_the_preference_page_writes_nothing_when_nothing_changed(preference_page, monkeypatch):
    from partcad_freecad import settings

    page, _, _ = preference_page
    page.loadSettings()
    monkeypatch.setattr(settings, "set_internal_state_dir", lambda value: pytest.fail("saved %r" % value))
    page.saveSettings()


def test_browsing_fills_in_the_folder_chosen_and_keeps_it_when_cancelled(preference_page, tmp_path):
    import os

    page, chosen, _ = preference_page

    page.browse()
    assert chosen["asked_from"] == os.path.expanduser("~")
    assert page.data_folder.text() == ""

    chosen["folder"] = str(tmp_path / "picked")
    page.browse()
    assert page.data_folder.text() == str(tmp_path / "picked")

    chosen["folder"] = ""
    page.browse()
    assert chosen["asked_from"] == str(tmp_path / "picked")
    assert page.data_folder.text() == str(tmp_path / "picked")
