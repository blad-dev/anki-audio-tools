"""Time how fast dialogs open: bare AnkiWebView, Qt widgets, and the original Settings."""

import json
import os
import statistics
import time
from pathlib import Path

import aqt
from aqt.qt import QDialog, QVBoxLayout, QLabel, QCheckBox, QComboBox, QSpinBox, QFormLayout, QTabWidget, QWidget
from aqt.webview import AnkiWebView

from e2e.helpers import wait_for_condition

OUT = Path(os.environ["AQE_MEASURE_OUT"])


def _ready(web):
    out = []
    web.evalWithCallback("document.readyState === 'complete' && !!document.getElementById('x')", out.append)
    wait_for_condition(lambda: bool(out), timeout=30, message="eval")
    return out[0]


def test_dialogs(anki_mw):
    result = {"webview": [], "qt_widgets_300": [], "settings_original": []}
    for _ in range(6):
        start = time.perf_counter()
        dialog = QDialog(anki_mw)
        layout = QVBoxLayout(dialog)
        web = AnkiWebView(parent=dialog)
        layout.addWidget(web)
        web.stdHtml("<div id='x'>hello</div>", context=dialog)
        dialog.show()
        wait_for_condition(lambda: _ready(web), timeout=30, message="webview")
        result["webview"].append((time.perf_counter() - start) * 1000)
        web.cleanup()
        dialog.close()
    for _ in range(6):
        start = time.perf_counter()
        dialog = QDialog(anki_mw)
        tabs = QTabWidget(dialog)
        QVBoxLayout(dialog).addWidget(tabs)
        for t in range(4):
            page = QWidget()
            form = QFormLayout(page)
            for i in range(25):
                form.addRow(QLabel(f"Option {t}-{i}"), [QCheckBox, QComboBox, QSpinBox][i % 3]())
            tabs.addTab(page, f"Tab {t}")
        dialog.show()
        aqt.QApplication.processEvents()
        result["qt_widgets_300"].append((time.perf_counter() - start) * 1000)
        dialog.close()
    try:
        from e2e.conftest import import_runtime_addon_module
        settings = import_runtime_addon_module(".settings")
        opener = getattr(settings, "open_settings_dialog", None) or getattr(settings, "show_settings_dialog", None)
        if opener:
            for _ in range(4):
                start = time.perf_counter()
                dialog = opener()
                web = dialog.web if dialog is not None and hasattr(dialog, "web") else None

                def visible():
                    if web is None:
                        return True
                    out = []
                    web.evalWithCallback("!!document.querySelector('button, [role=tab]')", out.append)
                    wait_for_condition(lambda: bool(out), timeout=30, message="eval")
                    return out[0]

                wait_for_condition(visible, timeout=30, message="settings")
                result["settings_original"].append((time.perf_counter() - start) * 1000)
                dialog.close()
        else:
            result["settings_original"] = [f"no opener: {[n for n in dir(settings) if 'open' in n or 'show' in n]}"]
    except Exception as error:  # noqa: BLE001
        result["settings_original"] = [repr(error)]
    result = {k: ([round(statistics.median(v[1:] or v)), round(v[0])] if v and isinstance(v[0], float) else v) for k, v in result.items()}
    OUT.write_text(json.dumps(result), encoding="utf-8")
