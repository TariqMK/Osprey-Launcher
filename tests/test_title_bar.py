"""Checks the window and dialog title bars follow the app's theme, not only the system setting."""

from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QDialog, QMenu

from osprey_launcher import app as app_module
from osprey_launcher.icons import IconCache
from osprey_launcher.store import Store


@pytest.fixture
def window(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    calls = []
    monkeypatch.setattr(
        app_module, "set_title_bar_dark", lambda w, dark: calls.append((w, dark))
    )
    store = Store(tmp_path, tmp_path)
    store.set_theme("dark")
    win = app_module.MainWindow(store, IconCache(tmp_path))
    yield win, store, calls
    QApplication.instance().removeEventFilter(win)
    win.close()


def last_for(calls, widget):
    """The last dark setting given to one window. Other tests may leave windows open."""
    return [dark for w, dark in calls if w is widget][-1]


def test_main_window_title_bar_follows_the_theme(window):
    win, store, calls = window
    assert last_for(calls, win) is True
    store.set_theme("light")
    win.apply_theme()
    assert last_for(calls, win) is False


def test_dialogs_get_the_theme_title_bar_when_they_open(window):
    win, store, calls = window
    dialog = QDialog(win)
    dialog.show()
    QApplication.processEvents()
    assert last_for(calls, dialog) is True

    store.set_theme("light")
    win.apply_theme()
    assert last_for(calls, dialog) is False
    dialog.close()


def test_menus_are_left_alone(window):
    win, _store, calls = window
    calls.clear()
    menu = QMenu(win)
    menu.addAction("Item")
    menu.show()
    QApplication.processEvents()
    assert all(w is not menu for w, _dark in calls)
    menu.close()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows sets the title bar")
def test_other_systems_do_nothing():
    QApplication.instance() or QApplication([])
    from PySide6.QtWidgets import QWidget

    assert app_module.set_title_bar_dark(QWidget(), True) is False
