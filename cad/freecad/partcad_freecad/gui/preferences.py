#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The addon's page in FreeCAD's preferences: Edit > Preferences > PartCAD.

One setting, the **data folder**: PartCAD's internal state directory for the
services this addon starts -- where the sandboxes, caches, git clones, Build vs
Buy choices and the daemons' sockets go. Empty, which is the default, leaves the
choice to PartCAD, so the addon shares all of that with every other PartCAD of
this user (see :func:`partcad_freecad.settings.internal_state_dir`).

FreeCAD builds the page from this class (``FreeCADGui.addPreferencePage``): it
shows ``form``, calls ``loadSettings`` when the dialog opens and
``saveSettings`` when it is accepted.
"""

import os

from .. import log, settings
from .qt import QtWidgets  # pyright: ignore[reportAttributeAccessIssue]

_EXPLANATION = (
    "Where PartCAD keeps its sandboxes, caches, git clones and your Build vs Buy choices for the "
    "packages opened here. It can grow to tens of gigabytes.\n\n"
    "Leave it empty to use the folder every PartCAD of yours uses: ~/.partcad, unless "
    "'pc system set internal-state-dir' or an installer chose another. A folder set here gets "
    "PartCAD services of its own. It applies to packages opened after it is changed."
)


class PreferencePage:
    """The "PartCAD" page: the data folder, and a button to browse for one."""

    def __init__(self, parent=None):
        self.form = QtWidgets.QWidget(parent)
        self.form.setWindowTitle("PartCAD")
        layout = QtWidgets.QVBoxLayout(self.form)

        explanation = QtWidgets.QLabel(_EXPLANATION)
        explanation.setWordWrap(True)
        layout.addWidget(explanation)

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Data folder:"))
        self.data_folder = QtWidgets.QLineEdit()
        self.data_folder.setPlaceholderText("PartCAD's default")
        row.addWidget(self.data_folder)
        browse = QtWidgets.QPushButton("Browse...")
        browse.clicked.connect(self.browse)
        row.addWidget(browse)
        layout.addLayout(row)
        layout.addStretch(1)

    def browse(self) -> None:
        start = self.data_folder.text().strip() or os.path.expanduser("~")
        path = QtWidgets.QFileDialog.getExistingDirectory(self.form, "PartCAD data folder", start)
        if path:
            self.data_folder.setText(path)

    def loadSettings(self) -> None:  # noqa: N802 - FreeCAD's API
        self.data_folder.setText(settings.get(settings.KEY_INTERNAL_STATE_DIR))

    def saveSettings(self) -> None:  # noqa: N802 - FreeCAD's API
        value = self.data_folder.text().strip()
        if value == settings.get(settings.KEY_INTERNAL_STATE_DIR).strip():
            return
        try:
            settings.set_internal_state_dir(value)
        except settings.StateDirNotAbsolute as error:
            # Kept as it was: a relative folder would be a different one for
            # every package.
            QtWidgets.QMessageBox.warning(self.form, "PartCAD", str(error))
            return
        log.info(
            "the data folder is now %s; it applies to packages opened from now on" % (value or "PartCAD's default")
        )
