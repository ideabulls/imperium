import logging

import structlog


class HideQuery(logging.Filter):
    """Cut the query string from the web server's access log: Zoho's sign-in
    answer carries a one-time code in it."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) == 5:
            a = list(record.args)
            a[2] = str(a[2]).split("?", 1)[0]
            record.args = tuple(a)
        return True


def configure_logging(level: str) -> None:
    logging.basicConfig(level=level.upper(), format="%(message)s")
    # httpx logs full addresses, which can hold tokens.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, HideQuery) for f in access.filters):
        access.addFilter(HideQuery())
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level.upper())),
    )
