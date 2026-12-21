"""Checks the update check without the network: versions, GitHub's answer, errors and the button."""

from __future__ import annotations

import io
import json
import os
import socket
import ssl
import sys
import urllib.error

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from osprey_launcher import app as app_module
from osprey_launcher import update_check as uc
from osprey_launcher.icons import IconCache
from osprey_launcher.store import Store

RELEASE = {
    "tag_name": "v1.2.0",
    "html_url": "https://github.com/TariqMK/Osprey-Launcher/releases/tag/v1.2.0",
    "body": "  New things.  ",
}


# Versions


@pytest.mark.parametrize(
    "text, expected",
    [
        ("1.2.3", (1, 2, 3)),
        ("v1.2.3", (1, 2, 3)),
        (" v0.10.0 ", (0, 10, 0)),
        ("0.0.0.dev0", None),
        ("1.2.0-new-sync.1", None),
        ("v1.2", None),
        ("", None),
    ],
)
def test_parse_version(text, expected):
    assert uc.parse_version(text) == expected


def test_versions_compare_as_numbers():
    assert uc.is_newer("0.10.0", "0.9.0")
    assert not uc.is_newer("0.9.0", "0.10.0")
    assert not uc.is_newer("v1.1.0", "1.1.0")
    assert not uc.is_newer("v1.2.0", "0.0.0.dev0")
    assert not uc.is_newer("v1.2.0", "1.2.0-new-sync.1")


def info(current, latest="v1.2.0"):
    return uc.parse_release({**RELEASE, "tag_name": latest}, current)


def test_newer_release():
    result = info("1.1.0")
    assert result.newer and result.offers_page
    assert uc.summary(result) == (
        "Osprey Launcher v1.2.0 is available.",
        "You have v1.1.0. Open the release page to download the new version.",
    )


def test_up_to_date():
    result = info("1.2.0")
    assert not result.newer and not result.offers_page
    assert uc.summary(result) == (
        "Osprey Launcher is up to date.",
        "v1.2.0 is the latest release.",
    )


def test_development_build_is_never_up_to_date():
    result = info("0.0.0.dev0")
    assert result.dev_build and not result.newer and result.offers_page
    assert uc.summary(result) == (
        "This is a development build.",
        "You are running v0.0.0.dev0. The latest release is v1.2.0.",
    )


def test_branch_build_is_never_up_to_date_or_older():
    result = info("1.3.0-new-sync.1")
    assert result.branch_build and not result.dev_build and not result.newer
    assert result.offers_page
    assert uc.summary(result) == (
        "This is a test build.",
        "You are running v1.3.0-new-sync.1. The latest release is v1.2.0.",
    )


# GitHub's answer


def test_reads_a_sample_release():
    result = uc.parse_release(RELEASE, "1.1.0")
    assert result.latest == "v1.2.0"
    assert result.url == RELEASE["html_url"]
    assert result.notes == "New things."


@pytest.mark.parametrize(
    "url", [None, 42, "http://github.com/x", "javascript:alert(1)"]
)
def test_missing_or_unsafe_url_falls_back_to_releases_page(url):
    data = {**RELEASE, "html_url": url}
    assert uc.parse_release(data, "1.1.0").url == uc.RELEASES_PAGE


def test_missing_notes_are_empty():
    data = {k: v for k, v in RELEASE.items() if k != "body"}
    assert uc.parse_release(data, "1.1.0").notes == ""


@pytest.mark.parametrize("data", [[], "x", {}, {"tag_name": "latest"}, {"tag_name": 3}])
def test_unreadable_answer(data):
    with pytest.raises(uc.UpdateError, match="can't read"):
        uc.parse_release(data, "1.1.0")


# The request


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def stub(monkeypatch, result):
    seen = {}

    def fake_urlopen(req, timeout, context):
        seen.update(req=req, timeout=timeout, context=context)
        if isinstance(result, BaseException):
            raise result
        return FakeResponse(result)

    monkeypatch.setattr(uc.urllib.request, "urlopen", fake_urlopen)
    return seen


def test_check_sends_one_plain_request(monkeypatch):
    seen = stub(monkeypatch, json.dumps(RELEASE).encode())
    result = uc.check("1.1.0")
    assert result.newer
    req = seen["req"]
    assert req.full_url == uc.LATEST_URL
    assert req.get_method() == "GET" and req.data is None
    assert req.get_header("User-agent") == uc.USER_AGENT
    assert req.get_header("Accept") == "application/vnd.github+json"
    assert seen["timeout"] == 10


def test_check_verifies_certificates(monkeypatch):
    seen = stub(monkeypatch, json.dumps(RELEASE).encode())
    uc.check("1.1.0")
    context = seen["context"]
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname
    if sys.version_info >= (3, 10):
        import truststore

        assert isinstance(context, truststore.SSLContext)


def http_error(code):
    return urllib.error.HTTPError(uc.LATEST_URL, code, "error", {}, None)


@pytest.mark.parametrize(
    "error, message",
    [
        (http_error(404), "No Osprey Launcher releases are published yet."),
        (
            http_error(403),
            "GitHub limits how often it can be checked. Try again in an hour.",
        ),
        (
            http_error(429),
            "GitHub limits how often it can be checked. Try again in an hour.",
        ),
        (http_error(500), "GitHub answered with error 500. Try again later."),
        (
            urllib.error.URLError("no route to host"),
            "Can't reach GitHub: no route to host. Check the internet connection.",
        ),
        (
            socket.timeout("timed out"),
            "Can't reach GitHub: timed out. Check the internet connection.",
        ),
        (
            urllib.error.URLError(
                ssl.SSLCertVerificationError(1, "certificate verify failed")
            ),
            (
                "Can't check GitHub's security certificate. Check the computer's date "
                "and time, and any antivirus or VPN that inspects web traffic."
            ),
        ),
        (
            urllib.error.URLError(ssl.SSLError(1, "handshake failure")),
            "Can't reach GitHub: handshake failure. Check the internet connection.",
        ),
    ],
    ids=[
        "404",
        "403",
        "429",
        "500",
        "no-connection",
        "timeout",
        "certificate",
        "other-tls",
    ],
)
def test_errors_are_written_for_the_user(monkeypatch, error, message):
    stub(monkeypatch, error)
    with pytest.raises(uc.UpdateError) as caught:
        uc.check("1.1.0")
    assert str(caught.value) == message


def test_invalid_json(monkeypatch):
    stub(monkeypatch, b"<html>")
    with pytest.raises(uc.UpdateError, match="can't read"):
        uc.check("1.1.0")


# The button


@pytest.fixture
def window(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(app_module, "set_title_bar_dark", lambda w, dark: None)
    shown = []

    def fake_exec(box):
        shown.append(box)
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    monkeypatch.setattr(
        QMessageBox, "warning", lambda parent, title, text: shown.append((title, text))
    )
    win = app_module.MainWindow(Store(tmp_path, tmp_path), IconCache(tmp_path))
    yield win, shown
    QApplication.instance().removeEventFilter(win)
    win.close()


class InlineRunner(app_module._UpdateRunner):
    """Runs the check straight away, so the test needs no thread."""

    def start(self):
        self._run()


def test_button_shows_the_plain_version_and_comes_after_the_content(window):
    win, _shown = window
    button = win.version_button
    assert button.text() == f"v{app_module.__version__}"
    assert button.toolTip() == "Check for updates"
    assert button.accessibleName() == f"Version v{app_module.__version__}"
    win.show()
    QApplication.processEvents()
    assert win.focusWidget() is not button
    order, widget = [], win.nextInFocusChain()
    while widget is not win:
        if widget.focusPolicy() & Qt.TabFocus:
            order.append(widget)
        widget = widget.nextInFocusChain()
    assert order.index(win.theme_button) < order.index(button)


def test_second_click_while_checking_does_nothing(window, monkeypatch):
    win, _shown = window
    started = []
    monkeypatch.setattr(app_module._UpdateRunner, "start", lambda r: started.append(r))
    win.check_for_updates()
    assert win.version_button.text() == "checking…"
    assert not win.version_button.isEnabled()
    win.check_for_updates()
    assert len(started) == 1


def test_newer_release_tints_the_button_and_offers_the_page(window, monkeypatch):
    win, shown = window
    monkeypatch.setattr(app_module, "_UpdateRunner", InlineRunner)
    monkeypatch.setattr(app_module, "__version__", "1.1.0")
    monkeypatch.setattr(uc, "check", lambda current: uc.parse_release(RELEASE, current))
    win.check_for_updates()
    button = win.version_button
    assert button.isEnabled() and button.text() == "v1.1.0"
    assert button.property("newerRelease") is True
    assert button.toolTip() == "v1.2.0 is available. Click for details."
    box = shown[-1]
    assert box.text() == "Osprey Launcher v1.2.0 is available."
    assert box.defaultButton().text() == "Open release page"
    assert box.detailedText() == "New things."


def test_failure_shows_the_message_and_restores_the_button(window, monkeypatch):
    win, shown = window
    monkeypatch.setattr(app_module, "_UpdateRunner", InlineRunner)

    def fail(current):
        raise uc.UpdateError("No Osprey Launcher releases are published yet.")

    monkeypatch.setattr(uc, "check", fail)
    win.check_for_updates()
    assert shown[-1] == (
        "Check for updates",
        "No Osprey Launcher releases are published yet.",
    )
    assert win.version_button.isEnabled()
    assert win.version_button.text() == f"v{app_module.__version__}"
