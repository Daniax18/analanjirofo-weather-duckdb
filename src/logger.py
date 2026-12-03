"""Logging setup: console output + rotating file in logs/pipeline.log."""
import logging
from logging.handlers import RotatingFileHandler

from src.config import LOG_FILE

LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def get_logger(name: str) -> logging.Logger:
    """Return a logger that writes to both the console and the log file."""
    logger = logging.getLogger(name)

    # Don't add handlers twice if get_logger is called again (e.g. Streamlit reruns)
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    formatter = logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        LOG_FILE,
        maxBytes=1_000_000,  # ~1 MB per file
        backupCount=3,       # keep pipeline.log.1, .2, .3
        encoding="utf-8",    # important on Windows
    )
    file_handler.setFormatter(formatter)

    logger.addHandler(console_handler)
    logger.addHandler(file_handler)
    logger.propagate = False
    return logger