from logging.config import fileConfig


def configure_logging() -> None:
    fileConfig("logging.conf", disable_existing_loggers=False)
