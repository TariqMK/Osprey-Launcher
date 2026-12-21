"""Asks GitHub whether a newer Osprey Launcher release exists.

Runs only when the user selects the version number in the header. It sends one request to
api.github.com and keeps nothing. Nothing is downloaded or installed: a newer release opens
its release page in the browser, and the user downloads it there.
"""

from __future__ import annotations

import json
import re
import socket
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass

from . import __version__

APP_NAME = "Osprey Launcher"
REPOSITORY = "TariqMK/Osprey-Launcher"
LATEST_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases"
TIMEOUT = 10  # Seconds.
USER_AGENT = f"OspreyLauncher/{__version__}"

_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_BRANCH_BUILD = re.compile(r"^v?\d+\.\d+\.\d+-[a-z0-9-]+\.\d+$")


class UpdateError(Exception):
    """A failed check. The message is the finished text the user sees."""


def parse_version(text: str) -> tuple[int, int, int] | None:
    match = _VERSION.match(text.strip()) if isinstance(text, str) else None
    return tuple(int(n) for n in match.groups()) if match else None


def is_newer(latest: str, current: str) -> bool:
    a, b = parse_version(latest), parse_version(current)
    return a is not None and b is not None and a > b


def _v(version: str) -> str:
    return version if version.startswith("v") else f"v{version}"


@dataclass(frozen=True)
class UpdateInfo:
    current: str  # The running version.
    latest: str  # The latest release tag.
    url: str  # The release page.
    notes: str  # The release notes.

    @property
    def branch_build(self) -> bool:
        return bool(_BRANCH_BUILD.match(self.current.strip()))

    @property
    def dev_build(self) -> bool:
        return parse_version(self.current) is None and not self.branch_build

    @property
    def newer(self) -> bool:
        return (
            not self.branch_build
            and not self.dev_build
            and is_newer(self.latest, self.current)
        )

    @property
    def offers_page(self) -> bool:
        return self.newer or self.dev_build or self.branch_build


def parse_release(data: object, current: str) -> UpdateInfo:
    if not isinstance(data, dict):
        raise UpdateError(_unreadable())
    tag = data.get("tag_name")
    if not isinstance(tag, str) or parse_version(tag) is None:
        raise UpdateError(_unreadable())
    url = data.get("html_url")
    if not isinstance(url, str) or not url.startswith("https://"):
        url = RELEASES_PAGE
    body = data.get("body")
    notes = body.strip() if isinstance(body, str) else ""
    return UpdateInfo(current=current, latest=tag.strip(), url=url, notes=notes)


def summary(info: UpdateInfo) -> tuple[str, str]:
    """Headline and detail text for the result dialog."""
    current, latest = _v(info.current), _v(info.latest)
    if info.branch_build:
        return (
            "This is a test build.",
            f"You are running {current}. The latest release is {latest}.",
        )
    if info.dev_build:
        return (
            "This is a development build.",
            f"You are running {current}. The latest release is {latest}.",
        )
    if info.newer:
        return (
            f"{APP_NAME} {latest} is available.",
            f"You have {current}. Open the release page to download the new version.",
        )
    return f"{APP_NAME} is up to date.", f"{current} is the latest release."


def ssl_context() -> ssl.SSLContext:
    """Checks certificates with the operating system's own verifier (truststore).

    Python's own check misses Windows root certificates that Windows hasn't downloaded yet,
    and a built macOS app has no certificate file at all. truststore needs Python 3.10 or
    later; on Python 3.9 (source runs only) Python's own full check is used instead.
    """
    try:
        import truststore
    except ImportError:
        return ssl.create_default_context()
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def _urlopen(req: urllib.request.Request, timeout: float):
    return urllib.request.urlopen(req, timeout=timeout, context=ssl_context())


def _unreadable() -> str:
    return f"GitHub sent an answer {APP_NAME} can't read. Try again later."


def check(current: str = __version__) -> UpdateInfo:
    """Sends the one request and returns the result. Blocks, so call it off the UI thread."""
    req = urllib.request.Request(
        LATEST_URL,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    try:
        with _urlopen(req, TIMEOUT) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise UpdateError(f"No {APP_NAME} releases are published yet.") from None
        if error.code in (403, 429):
            raise UpdateError(
                "GitHub limits how often it can be checked. Try again in an hour."
            ) from None
        raise UpdateError(
            f"GitHub answered with error {error.code}. Try again later."
        ) from None
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as error:
        reason = getattr(error, "reason", None) or error
        if isinstance(reason, ssl.SSLCertVerificationError):
            raise UpdateError(
                "Can't check GitHub's security certificate. Check the computer's date and "
                "time, and any antivirus or VPN that inspects web traffic."
            ) from None
        raise UpdateError(
            f"Can't reach GitHub: {reason}. Check the internet connection."
        ) from None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise UpdateError(_unreadable()) from None
    return parse_release(data, current)
