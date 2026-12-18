from __future__ import annotations

from aqt import gui_hooks, mw
from aqt.qt import QAction, QKeySequence

from .config_store import ADDON_PACKAGE
from .history_log import LogViewerDialog
from .main_dialog import MainCardDialog
from .settings_dialog import SettingsDialog

_main_dialog: MainCardDialog | None = None
_menu_added: bool = False


def open_main_dialog() -> None:
    global _main_dialog
    if mw is None or mw.col is None:
        return
    if _main_dialog is None or not _main_dialog.isVisible():
        _main_dialog = MainCardDialog(mw)
    else:
        _main_dialog._populate_decks()
        _main_dialog._refresh_model_badge()
    _main_dialog.show()
    _main_dialog.raise_()
    _main_dialog.activateWindow()


def open_settings_dialog() -> None:
    if mw is None:
        return
    dlg = SettingsDialog(mw)
    dlg.exec()


def open_logs_dialog() -> None:
    if mw is None:
        return
    dlg = LogViewerDialog(mw)
    dlg.exec()


def _setup_menu() -> None:
    global _menu_added
    if mw is None or _menu_added:
        return
    if not hasattr(mw, "form") or not hasattr(mw.form, "menuTools"):
        return

    open_action = QAction("AI 智能制卡...", mw)
    open_action.setShortcut(QKeySequence("Ctrl+Shift+G"))
    open_action.triggered.connect(open_main_dialog)
    mw.form.menuTools.addAction(open_action)

    logs_action = QAction("AI 智能制卡日志...", mw)
    logs_action.triggered.connect(open_logs_dialog)
    mw.form.menuTools.addAction(logs_action)

    settings_action = QAction("AI 智能制卡设置...", mw)
    settings_action.triggered.connect(open_settings_dialog)
    mw.form.menuTools.addAction(settings_action)

    _menu_added = True


if mw is not None:
    mw.addonManager.setConfigAction(ADDON_PACKAGE, open_settings_dialog)
    _setup_menu()

gui_hooks.profile_did_open.append(_setup_menu)
