"""Shared test settings. The runs' politeness pauses are real seconds between real requests; a test asks fakes in
memory, so it need not wait (the suite took about 3.5 minutes, nearly all of it these pauses)."""

import functools

import pytest


@pytest.fixture(autouse=True)
def no_politeness_pauses(monkeypatch):
    from agoranome_inspector import measure, signs

    monkeypatch.setattr(measure, "Settings", functools.partial(
        measure.Settings, host_pause=0, retry_pause=0, confirm_pause=0))
    defaults = list(signs.ChainReader.__init__.__defaults__)     # chunk, pause, sleep, tries
    defaults[1] = 0
    monkeypatch.setattr(signs.ChainReader.__init__, "__defaults__", tuple(defaults))
    monkeypatch.setattr(signs, "RETRY_PAUSE", 0.0)
