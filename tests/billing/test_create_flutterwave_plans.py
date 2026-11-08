"""Operator script that creates the six USD Flutterwave plans (no DB, no real network)."""

import importlib.util
import json
from pathlib import Path

import httpx
import pytest

from app.core.config import settings
from app.services.billing.providers.base import ProviderError
from app.services.billing.providers.flutterwave import FlutterwaveProvider

KEY = "FLWSECK_TEST-supersecretkey-do-not-print"

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "create_flutterwave_plans.py"
_spec = importlib.util.spec_from_file_location("create_flutterwave_plans", _SCRIPT)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)

EXPECTED = {
    "FLUTTERWAVE_PLAN_LITE_MONTHLY": ("Luran Lite Monthly (USD)", "15.00", "monthly"),
    "FLUTTERWAVE_PLAN_LITE_ANNUAL": ("Luran Lite Yearly (USD)", "150.00", "yearly"),
    "FLUTTERWAVE_PLAN_PROFESSIONAL_MONTHLY": (
        "Luran Professional Monthly (USD)",
        "40.00",
        "monthly",
    ),
    "FLUTTERWAVE_PLAN_PROFESSIONAL_ANNUAL": (
        "Luran Professional Yearly (USD)",
        "400.00",
        "yearly",
    ),
    "FLUTTERWAVE_PLAN_GROWTH_MONTHLY": ("Luran Growth Monthly (USD)", "70.00", "monthly"),
    "FLUTTERWAVE_PLAN_GROWTH_ANNUAL": ("Luran Growth Yearly (USD)", "700.00", "yearly"),
}


@pytest.fixture(autouse=True)
def _cfg(monkeypatch):
    monkeypatch.setattr(settings, "FLUTTERWAVE_SECRET_KEY", KEY)

    async def _instant(_):
        return None

    monkeypatch.setattr("app.services.billing.providers.flutterwave.asyncio.sleep", _instant)


class FakeFlutterwave:
    """In-memory /payment-plans: paged GET, POST creates; records every request."""

    def __init__(self, existing=None, per_page=100, total_pages_override=None):
        self.plans = list(existing or [])
        self.per_page = per_page
        self.total_pages_override = total_pages_override
        self.requests: list[httpx.Request] = []
        self._next_id = 9000

    @property
    def creates(self):
        return [r for r in self.requests if r.method == "POST"]

    @property
    def mutations(self):
        return [r for r in self.requests if r.method != "GET"]

    def transport(self):
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.url.path.endswith("/payment-plans")
        if request.method == "POST":
            body = json.loads(request.content)
            self._next_id += 1
            plan = {
                "id": self._next_id,
                "name": body["name"],
                "amount": float(body["amount"]),
                "interval": body["interval"],
                "currency": body["currency"],
                "status": "active",
            }
            self.plans.append(plan)
            return httpx.Response(200, json={"status": "success", "data": plan})
        page = int(request.url.params.get("page", "1"))
        chunk = self.plans[(page - 1) * self.per_page : page * self.per_page]
        total = max(1, -(-len(self.plans) // self.per_page))
        if self.total_pages_override:
            total = self.total_pages_override
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": chunk,
                "meta": {"page_info": {"total_pages": total, "current_page": page}},
            },
        )


def _plan(pid, name, amount, interval, *, currency="USD", status="active"):
    return {
        "id": pid,
        "name": name,
        "amount": amount,
        "interval": interval,
        "currency": currency,
        "status": status,
    }


def _all_existing(start=100):
    return [
        _plan(start + i, name, float(amount), interval)
        for i, (name, amount, interval) in enumerate(EXPECTED.values())
    ]


def _provider(fake):
    return FlutterwaveProvider(None, transport=fake.transport())


async def test_empty_list_creates_all_six():
    fake = FakeFlutterwave()
    result = await script.ensure_plans(_provider(fake))
    assert len(fake.creates) == 6
    assert set(result) == set(EXPECTED)
    assert all(v.isdigit() for v in result.values())
    assert len(set(result.values())) == 6
    bodies = [json.loads(r.content) for r in fake.creates]
    assert {(b["name"], b["amount"], b["interval"], b["currency"]) for b in bodies} == {
        (name, amount, interval, "USD") for name, amount, interval in EXPECTED.values()
    }


async def test_all_existing_reuses_six_and_creates_nothing():
    existing = _all_existing()
    fake = FakeFlutterwave(existing)
    result = await script.ensure_plans(_provider(fake))
    assert fake.mutations == []
    assert result == {key: str(existing[i]["id"]) for i, key in enumerate(EXPECTED)}


async def test_second_run_is_idempotent():
    fake = FakeFlutterwave()
    first = await script.ensure_plans(_provider(fake))
    second = await script.ensure_plans(_provider(fake))
    assert first == second
    assert len(fake.creates) == 6


async def test_different_amount_creates_one_new_plan_and_leaves_old_untouched(capsys):
    existing = _all_existing()
    existing[0]["amount"] = 12.0  # Lite Monthly drifted
    snapshot = json.loads(json.dumps(existing))
    fake = FakeFlutterwave(existing)
    result = await script.ensure_plans(_provider(fake))
    assert len(fake.creates) == 1
    assert json.loads(fake.creates[0].content)["name"] == "Luran Lite Monthly (USD)"
    assert result["FLUTTERWAVE_PLAN_LITE_MONTHLY"] not in ("100", "")
    assert result["FLUTTERWAVE_PLAN_LITE_MONTHLY"] == "9001"
    assert fake.plans[:6] == snapshot  # old rows never mutated
    assert [r.method for r in fake.requests if r.method not in ("GET", "POST")] == []
    err = capsys.readouterr().err
    assert "100" in err and "Luran Lite Monthly (USD)" in err


@pytest.mark.parametrize(
    "tweak",
    [
        {"interval": "monthly"},  # Lite Annual listed with the wrong interval
        {"currency": "NGN"},
        {"status": "cancelled"},
    ],
)
async def test_non_matching_plan_is_never_reused(tweak):
    existing = _all_existing()
    existing[1].update(tweak)  # Lite Yearly
    fake = FakeFlutterwave(existing)
    result = await script.ensure_plans(_provider(fake))
    assert len(fake.creates) == 1
    assert json.loads(fake.creates[0].content)["name"] == "Luran Lite Yearly (USD)"
    assert result["FLUTTERWAVE_PLAN_LITE_ANNUAL"] == "9001"


async def test_pagination_over_two_pages_finds_plans_on_page_two():
    existing = _all_existing()
    fake = FakeFlutterwave(existing, per_page=3)
    result = await script.ensure_plans(_provider(fake))
    pages = [r.url.params["page"] for r in fake.requests if r.method == "GET"]
    assert pages == ["1", "2"]
    assert fake.mutations == []
    assert len(result) == 6


async def test_page_cap_hit_errors_out_instead_of_creating():
    fake = FakeFlutterwave(_all_existing()[:2], per_page=1, total_pages_override=500)
    with pytest.raises(ProviderError):
        await script.ensure_plans(_provider(fake))
    assert fake.mutations == []


async def test_dry_run_makes_no_create_calls():
    fake = FakeFlutterwave(_all_existing()[:2])
    result = await script.ensure_plans(_provider(fake), apply=False)
    assert fake.mutations == []
    assert set(result) == set(list(EXPECTED)[:2])  # only the ones that already exist


def _run(argv, fake, monkeypatch):
    return script.main(argv, transport=fake.transport())


def test_main_default_is_dry_run(capsys, monkeypatch):
    fake = FakeFlutterwave(_all_existing()[:1])
    code = _run([], fake, monkeypatch)
    out, err = capsys.readouterr()
    assert code == 0
    assert fake.mutations == []
    assert out.splitlines() == ["FLUTTERWAVE_PLAN_LITE_MONTHLY=100"]
    assert "dry run" in err.lower()
    assert "FLUTTERWAVE_PLAN_GROWTH_ANNUAL" in err  # lists what it would create


def test_main_dry_run_flag_is_an_explicit_noop(capsys, monkeypatch):
    fake = FakeFlutterwave()
    assert _run(["--dry-run"], fake, monkeypatch) == 0
    assert fake.mutations == []
    assert capsys.readouterr().out == ""


def test_main_dry_run_and_apply_conflict(capsys, monkeypatch):
    fake = FakeFlutterwave()
    with pytest.raises(SystemExit) as exc:
        _run(["--dry-run", "--apply"], fake, monkeypatch)
    assert exc.value.code != 0
    assert fake.requests == []


def test_main_apply_prints_only_key_id_lines_on_stdout(capsys, monkeypatch):
    fake = FakeFlutterwave()
    assert _run(["--apply"], fake, monkeypatch) == 0
    out, err = capsys.readouterr()
    lines = out.splitlines()
    assert len(lines) == 6
    for line in lines:
        key, _, value = line.partition("=")
        assert key in EXPECTED and value.isdigit()
    assert [line.split("=")[0] for line in lines] == list(EXPECTED)
    assert KEY not in out and KEY not in err
    assert len(fake.creates) == 6


def test_main_missing_key_exits_nonzero_with_no_secret(capsys, monkeypatch):
    monkeypatch.setattr(settings, "FLUTTERWAVE_SECRET_KEY", None)
    fake = FakeFlutterwave()
    code = _run(["--apply"], fake, monkeypatch)
    out, err = capsys.readouterr()
    assert code != 0
    assert out == ""
    assert "FLUTTERWAVE_SECRET_KEY is not configured" in err
    assert fake.requests == []


def test_main_provider_error_exits_nonzero_without_leaking(capsys, monkeypatch):
    def boom(request):
        return httpx.Response(401, json={"message": f"bad key {KEY}"})

    code = script.main(["--apply"], transport=httpx.MockTransport(boom))
    out, err = capsys.readouterr()
    assert code != 0
    assert out == ""
    assert KEY not in out and KEY not in err
    assert "bad key" not in err


def test_help_never_mentions_the_key(capsys):
    with pytest.raises(SystemExit):
        script.main(["--help"])
    assert KEY not in capsys.readouterr().out
