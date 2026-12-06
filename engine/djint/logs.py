from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from . import config


def setup(level: int = logging.INFO) -> None:
    config.ensure_dirs()
    root = logging.getLogger()
    if any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        return
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    fh = RotatingFileHandler(config.LOG_DIR / "engine.log", maxBytes=5_000_000, backupCount=5)
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.addHandler(fh)
    root.addHandler(sh)
    root.setLevel(level)
    for m in config.MOVED:   # the folder move from the app's old name, if it happened at this start
        logging.getLogger("djint").info("data folder: %s", m)
