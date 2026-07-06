# Created by: Mustafa Can Caliskan, Jun 2026
# Description: Shared logger factory. Every process logs to stdout (visible via
#              `docker compose logs`) and to a per-node file under LOG_DIR, which
#              is bind-mounted to ./logs on the host so logs persist outside the
#              containers.

from __future__ import annotations

import logging
import os
import sys

LOG_DIR = os.environ.get("LOG_DIR", "logs")
_FORMAT = "%(asctime)s %(name)s %(levelname)s %(message)s"


def get_logger(name: str) -> logging.Logger:
    """Return a logger that writes to stdout and to LOG_DIR/<name>.log."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    formatter = logging.Formatter(_FORMAT)

    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(formatter)
    logger.addHandler(stream)

    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        file_handler = logging.FileHandler(os.path.join(LOG_DIR, f"{name}.log"))
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        # No writable log dir (e.g. unit tests): stdout logging still works.
        pass

    return logger
