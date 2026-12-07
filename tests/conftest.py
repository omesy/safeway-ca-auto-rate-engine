import copy
import json
import sys
import warnings
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore", category=DeprecationWarning)

FULL = json.loads((ROOT / "examples/canonical_walk11_full.json").read_text())
TODAY = date(2026, 12, 6)


@pytest.fixture(autouse=True)
def pinned_clock(monkeypatch):
    """Tests run as if today were 2026-12-06 with a filing catalog checked that same day, so date-window and
    freshness behaviour do not depend on the wall clock; test_freshness.py exercises the real catalog date."""
    from engine import rating
    from service import validation
    monkeypatch.setattr(validation, "today", lambda: TODAY)
    monkeypatch.setitem(rating.CATALOG, "refreshed", TODAY.isoformat())


@pytest.fixture
def api():
    from fastapi.testclient import TestClient

    from service.app import app
    from service.symbols import Decoded

    class Decoder:
        def decode(self, vin):
            return Decoded(2021, "TOYOTA", "PRIUS", None, "Hatchback", "fake decoder")

    saved = app.state.decoder, app.state.providers
    app.state.decoder, app.state.providers = Decoder(), []
    yield TestClient(app, raise_server_exceptions=False)
    app.state.decoder, app.state.providers = saved


@pytest.fixture
def full():
    return copy.deepcopy(FULL)


def quote(api, body, **params):
    return api.post("/v1/quote", json=body, params={"include_trace": "false", **params})


def examples(api):
    return api.get("/v1/examples").json()


def error_code(r):
    e = r.json()["error"]
    return e["code"] if isinstance(e, dict) else e
