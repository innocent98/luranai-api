import re

import pytest


@pytest.fixture
def raw_model_text(monkeypatch):
    """The matcher tests feed the eval real model replies as the model wrote them (with `#7`
    handles). The customer text is cleaned in the app, and the eval's own leak check has its own
    tests (`test_customer_text.py`), so here the leak check is off."""
    from tests.offerings_ai.test_eval_harness import ev

    monkeypatch.setattr(ev, "_HANDLE", re.compile(r"(?!)"))
