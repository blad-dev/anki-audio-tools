"""pytest plugin: print modal dialogs instead of waiting for a click that never comes."""

import sys


def pytest_configure(config):
    from PyQt6.QtWidgets import QDialog, QLabel, QMessageBox, QTextEdit

    def report(self, *args):
        parts = [type(self).__name__, self.windowTitle()]
        if isinstance(self, QMessageBox):
            parts.append(self.text())
        parts += [label.text() for label in self.findChildren(QLabel)]
        parts += [edit.toPlainText() for edit in self.findChildren(QTextEdit)]
        text = " | ".join(part for part in parts if part)[:3000]
        sys.__stderr__.write("\n[MODAL] " + text.encode("ascii", "replace").decode() + "\n")
        sys.__stderr__.flush()
        return 0

    QDialog.exec = report
    QMessageBox.exec = report
