import pytest

from djint import config, updates

BODY = """ARC for macOS, for Macs with Apple Silicon.

**New in 9.9.0**
- **Mix mode** in the Transition Lab.
- Automatic hot cues.

**Install**
1. Download the .dmg.
"""


def release(tag="v9.9.0", url=None, body=BODY):
    return {"tag_name": tag, "name": f"ARC {tag}", "html_url": url or f"https://github.com/{updates.REPO}/releases/tag/{tag}",
            "published_at": "2026-12-06T06:06:14Z", "body": body,
            "assets": [{"name": "ARC-9.9.0-macos-arm64.dmg", "size": 123}, {"name": "x.sha256", "size": 92}]}


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    opened = []
    monkeypatch.setattr(updates.subprocess, "run", lambda args, check=False: opened.append(args))
    return opened


def test_versions():
    assert updates.parse_version("v0.5.1") == (0, 5, 1)
    assert updates.parse_version("1.2") == (1, 2, 0)
    assert updates.parse_version("0.6.0-beta") is None
    assert updates.is_newer("v0.5.1", "0.5.0") and updates.is_newer("0.10.0", "0.9.9")
    assert not updates.is_newer("0.5.0", "0.5.0") and not updates.is_newer("0.4.1", "0.5.0")
    assert not updates.is_newer("garbage", "0.5.0")


def test_newer_release_is_shown_with_its_notes():
    s = updates.check(fetch=lambda: release(), now=1000)
    assert s["update_available"] and s["show"]
    assert s["latest"]["version"] == "9.9.0" and s["latest"]["dmg"] == {"name": "ARC-9.9.0-macos-arm64.dmg", "size": 123}
    assert "Mix mode" in s["latest"]["notes"] and "Install" not in s["latest"]["notes"]


def test_same_version_is_not_an_update():
    s = updates.check(fetch=lambda: release(tag="v" + config.ENGINE_VERSION), now=1000)
    assert not s["update_available"] and not s["show"]


def test_checks_at_most_once_a_day_unless_forced():
    calls = []
    f = lambda: calls.append(1) or release()  # noqa: E731
    updates.check(fetch=f, now=1000)
    updates.check(fetch=f, now=1000 + 3600)
    assert len(calls) == 1
    updates.check(fetch=f, now=1000 + updates.INTERVAL_S)
    updates.check(force=True, fetch=f, now=1000 + updates.INTERVAL_S + 1)
    assert len(calls) == 3


def test_turned_off_means_no_request():
    updates.set_enabled(False)
    calls = []
    s = updates.check(fetch=lambda: calls.append(1) or release(), now=1000)
    assert calls == [] and not s["enabled"]
    s = updates.check(force=True, fetch=lambda: calls.append(1) or release(), now=1000)   # "Check now" still works
    assert calls == [1] and s["update_available"]


def test_offline_keeps_the_last_answer():
    updates.check(fetch=lambda: release(), now=1000)

    def offline():
        raise OSError("no network")
    s = updates.check(fetch=offline, now=1000 + updates.INTERVAL_S)
    assert s["error"].startswith("could not reach GitHub") and s["latest"]["version"] == "9.9.0"


def test_later_hides_only_that_version():
    updates.check(fetch=lambda: release(), now=1000)
    assert not updates.dismiss("9.9.0")["show"]
    s = updates.check(force=True, fetch=lambda: release(tag="v9.9.1"), now=2000)
    assert s["show"]


def test_only_this_repositorys_pages_are_opened(fresh):
    updates.check(fetch=lambda: release(url="https://evil.example/arc"), now=1000)
    assert updates.status()["latest"]["url"] == f"https://github.com/{updates.REPO}/releases/tag/v9.9.0"
    assert updates.open_release()["url"].startswith(f"https://github.com/{updates.REPO}/releases/")
    assert fresh[-1][0] == "open"


def test_notes_without_section_fall_back_to_the_start():
    assert updates.what_is_new("Just fixes.") == "Just fixes."
