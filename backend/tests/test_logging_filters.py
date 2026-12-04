"""log_config.json filters: the harmless Windows connection-reset traceback is hidden, real errors are not."""

import json
import logging
import logging.config
from pathlib import Path

import pytest

from core.logging_filters import HideWindowsConnectionReset

CALLBACK = "Exception in callback _ProactorBasePipeTransport._call_connection_lost()"


def _record(message, error):
    try:
        raise error
    except Exception as exc:  # noqa: BLE001
        exc_info = (type(exc), exc, exc.__traceback__)
    return logging.LogRecord("asyncio", logging.ERROR, __file__, 1, message, None, exc_info)


def test_hides_the_connection_reset_on_connection_lost():
    assert not HideWindowsConnectionReset().filter(_record(CALLBACK, ConnectionResetError(10054, "forcibly closed")))


@pytest.mark.parametrize("message, error", [
    (CALLBACK, RuntimeError("something else")),
    ("Task exception was never retrieved", ConnectionResetError(10054, "forcibly closed")),
])
def test_other_asyncio_errors_are_still_logged(message, error):
    assert HideWindowsConnectionReset().filter(_record(message, error))


def test_log_config_applies_it_to_the_asyncio_logger():
    config = json.loads((Path(__file__).resolve().parents[1] / "log_config.json").read_text(encoding="utf-8"))
    names = config["loggers"]["asyncio"]["filters"]
    factories = [logging.config.BaseConfigurator({}).resolve(config["filters"][name]["()"]) for name in names]
    assert HideWindowsConnectionReset in factories
