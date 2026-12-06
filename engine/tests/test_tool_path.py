import os

from djint import config


def test_finder_path_gets_homebrew_folders():
    p = config.extend_path("/usr/bin:/bin:/usr/sbin:/sbin").split(os.pathsep)
    assert p[:4] == ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]          # the given PATH keeps priority
    assert p[4:] == ["/opt/homebrew/bin", "/usr/local/bin"]


def test_no_duplicates_and_empty_path():
    assert config.extend_path("/opt/homebrew/bin:/usr/bin").split(os.pathsep) == \
        ["/opt/homebrew/bin", "/usr/bin", "/usr/local/bin"]
    assert config.extend_path(None) == os.pathsep.join(config.EXTRA_TOOL_DIRS)


def test_engine_process_path_is_extended():
    assert "/opt/homebrew/bin" in os.environ["PATH"].split(os.pathsep)
