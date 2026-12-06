"""Update notice: asks GitHub, at most once a day, whether a newer ARC has been released.

The only network request ARC makes. It is a plain GET of the repository's latest public release
(https://api.github.com/repos/<REPO>/releases/latest): nothing about the user, the library or the
machine is sent, apart from what any HTTP request carries (the address it comes from, and a
generic user agent). It can be turned off; it never downloads or installs anything, it only says a
new version exists and opens its release page in the browser when asked. Offline is normal: a
failed check is remembered quietly and tried again at the next interval.

State lives in <data>/updates.json: {enabled, checked_at, latest, error, dismissed}."""
from __future__ import annotations

import json
import logging
import re
import ssl
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Callable

from . import config

log = logging.getLogger(__name__)

REPO = "josephkatsitadze/arc"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases"
INTERVAL_S = 24 * 3600
TIMEOUT_S = 6
NOTES_MAX = 2000

DEFAULTS = {"enabled": True, "checked_at": None, "latest": None, "error": None, "dismissed": None}


def _path() -> Path:
    return config.DATA_DIR / "updates.json"


def load() -> dict:
    try:
        d = json.loads(_path().read_text())
        return {**DEFAULTS, **{k: d.get(k, v) for k, v in DEFAULTS.items()}}
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save(state: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: state.get(k) for k in DEFAULTS}, indent=1))
    tmp.replace(p)


def parse_version(v: str | None) -> tuple[int, ...] | None:
    """'v0.5.1' or '0.5.1' -> (0, 5, 1); anything else (pre-release suffixes included) -> None."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.(\d+))?", (v or "").strip())
    return tuple(int(x or 0) for x in m.groups()) if m else None


def is_newer(latest: str | None, current: str | None = None) -> bool:
    a, b = parse_version(latest), parse_version(current or config.ENGINE_VERSION)
    return bool(a and b and a > b)


def _ssl_context() -> ssl.SSLContext:
    # the bundled Python has no system certificate store of its own; certifi ships with the engine
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        return ssl.create_default_context()


def fetch_latest() -> dict:
    """GitHub's latest published release (drafts and pre-releases are never 'latest')."""
    rq = urllib.request.Request(API_URL, headers={"Accept": "application/vnd.github+json",
                                                  "User-Agent": "ARC-update-check"})
    with urllib.request.urlopen(rq, timeout=TIMEOUT_S, context=_ssl_context()) as r:
        return json.loads(r.read().decode("utf-8"))


def _release_url(url: str | None, tag: str) -> str:
    """Only ever this repository's own release pages."""
    if isinstance(url, str) and url.startswith(f"https://github.com/{REPO}/releases/"):
        return url
    return f"{RELEASES_URL}/tag/{tag}"


def summarise(rel: dict) -> dict:
    tag = str(rel.get("tag_name") or "")
    dmg = next((a for a in rel.get("assets") or [] if str(a.get("name", "")).endswith(".dmg")), None)
    return {
        "version": tag.lstrip("v"),
        "name": rel.get("name") or tag,
        "url": _release_url(rel.get("html_url"), tag),
        "published_at": rel.get("published_at"),
        "notes": what_is_new(str(rel.get("body") or "")),
        "dmg": {"name": dmg.get("name"), "size": dmg.get("size")} if dmg else None,
    }


def what_is_new(body: str) -> str:
    """The release notes' "New in …" section if there is one (install steps don't belong in a notice),
    else the start of the notes; markdown left as it is, the UI shows it as plain lines."""
    m = re.search(r"\*\*New in[^\n]*\*\*\s*\n(.*?)(?:\n\s*\*\*[^\n]*\*\*\s*\n|\Z)", body, re.S)
    text = (m.group(1) if m else body).strip()
    return text[:NOTES_MAX]


def status(state: dict | None = None) -> dict:
    s = state or load()
    latest = s.get("latest") or None
    newer = bool(latest and is_newer(latest.get("version")))
    return {
        "current": config.ENGINE_VERSION,
        "enabled": bool(s.get("enabled")),
        "checked_at": s.get("checked_at"),
        "error": s.get("error"),
        "latest": latest,
        "update_available": newer,
        # shown unless the user said "later" to exactly this version
        "show": newer and s.get("dismissed") != latest.get("version"),
        "releases_url": RELEASES_URL,
    }


def check(force: bool = False, fetch: Callable[[], dict] = fetch_latest, now: float | None = None) -> dict:
    """Checks GitHub when enabled and due (or forced by the user), then returns status()."""
    s = load()
    now = time.time() if now is None else now
    due = not s.get("checked_at") or now - float(s["checked_at"]) >= INTERVAL_S
    if not (force or (s.get("enabled") and due)):
        return status(s)
    try:
        s["latest"] = summarise(fetch())
        s["error"] = None
    except Exception as e:  # noqa: BLE001  offline, rate-limited, GitHub down: say so, keep the last answer
        s["error"] = f"could not reach GitHub ({type(e).__name__})"
        log.info("update check failed: %s", e)
    s["checked_at"] = now
    save(s)
    return status(s)


def set_enabled(enabled: bool) -> dict:
    s = load()
    s["enabled"] = bool(enabled)
    save(s)
    return status(s)


def dismiss(version: str) -> dict:
    s = load()
    s["dismissed"] = version
    save(s)
    return status(s)


def open_release() -> dict:
    """Opens the newest known release page (or the releases list) in the default browser."""
    latest = load().get("latest") or {}
    url = latest.get("url") if str(latest.get("url", "")).startswith(f"https://github.com/{REPO}/releases/") else RELEASES_URL
    subprocess.run(["open", url], check=False)
    return {"ok": True, "url": url}
