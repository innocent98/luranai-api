"""Operator script that creates the six USD Flutterwave plans (no DB, no real network)."""

import asyncio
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

    def __init__(
        self, existing=None, per_page=100, total_pages_override=None, fail_post_number=None
    ):
        self.fail_post_number = fail_post_number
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
            if self.fail_post_number == len(self.creates):
                return httpx.Response(400, json={"message": f"rejected {KEY}"})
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
    result = await script.ensure_plans(_provider(fake), apply=True)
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
    result = await script.ensure_plans(_provider(fake), apply=True)
    assert fake.mutations == []
    assert result == {key: str(existing[i]["id"]) for i, key in enumerate(EXPECTED)}


async def test_second_run_is_idempotent():
    fake = FakeFlutterwave()
    first = await script.ensure_plans(_provider(fake), apply=True)
    second = await script.ensure_plans(_provider(fake), apply=True)
    assert first == second
    assert len(fake.creates) == 6


async def test_different_amount_creates_one_new_plan_and_leaves_old_untouched(capsys):
    existing = _all_existing()
    existing[0]["amount"] = 12.0  # Lite Monthly drifted
    snapshot = json.loads(json.dumps(existing))
    fake = FakeFlutterwave(existing)
    result = await script.ensure_plans(_provider(fake), apply=True)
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
    result = await script.ensure_plans(_provider(fake), apply=True)
    assert len(fake.creates) == 1
    assert json.loads(fake.creates[0].content)["name"] == "Luran Lite Yearly (USD)"
    assert result["FLUTTERWAVE_PLAN_LITE_ANNUAL"] == "9001"


async def test_pagination_over_two_pages_finds_plans_on_page_two():
    existing = _all_existing()
    fake = FakeFlutterwave(existing, per_page=3)
    result = await script.ensure_plans(_provider(fake), apply=True)
    pages = [r.url.params["page"] for r in fake.requests if r.method == "GET"]
    assert pages == ["1", "2"]
    assert fake.mutations == []
    assert len(result) == 6


async def test_page_cap_hit_errors_out_instead_of_creating():
    fake = FakeFlutterwave(_all_existing()[:2], per_page=1, total_pages_override=500)
    with pytest.raises(ProviderError):
        await script.ensure_plans(_provider(fake), apply=True)
    assert fake.mutations == []


async def test_dry_run_makes_no_create_calls():
    fake = FakeFlutterwave(_all_existing()[:2])
    result = await script.ensure_plans(_provider(fake), apply=False)
    assert fake.mutations == []
    assert set(result) == set(list(EXPECTED)[:2])  # only the ones that already exist


def _run(argv, fake):
    return script.main(argv, transport=fake.transport())


def test_main_default_is_dry_run(capsys):
    fake = FakeFlutterwave(_all_existing()[:1])
    code = _run([], fake)
    out, err = capsys.readouterr()
    assert code == 0
    assert fake.mutations == []
    assert out.splitlines() == ["FLUTTERWAVE_PLAN_LITE_MONTHLY=100"]
    assert "dry run" in err.lower()
    assert "FLUTTERWAVE_PLAN_GROWTH_ANNUAL" in err  # lists what it would create


def test_main_dry_run_flag_is_an_explicit_noop(capsys):
    fake = FakeFlutterwave()
    assert _run(["--dry-run"], fake) == 0
    assert fake.mutations == []
    assert capsys.readouterr().out == ""


def test_main_dry_run_and_apply_conflict():
    fake = FakeFlutterwave()
    with pytest.raises(SystemExit) as exc:
        _run(["--dry-run", "--apply"], fake)
    assert exc.value.code != 0
    assert fake.requests == []


def test_main_apply_prints_only_key_id_lines_on_stdout(capsys):
    fake = FakeFlutterwave()
    assert _run(["--apply"], fake) == 0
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
    code = _run(["--apply"], fake)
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


# ---- fix wave A: safe failure modes against LIVE keys ------------------------------------------


def test_ensure_plans_requires_an_explicit_apply_choice():
    fake = FakeFlutterwave()
    with pytest.raises(TypeError):
        script.ensure_plans(_provider(fake))  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        script.ensure_plans(_provider(fake), True)  # type: ignore[misc]  # keyword-only
    assert fake.requests == []


def test_partial_failure_prints_every_created_id_before_failing(capsys):
    """The third create is rejected: the two ids already created must not be lost."""
    fake = FakeFlutterwave(fail_post_number=3)
    code = script.main(["--apply"], transport=fake.transport())
    out, err = capsys.readouterr()
    assert code == 2
    assert out.splitlines() == [
        "FLUTTERWAVE_PLAN_LITE_MONTHLY=9001",
        "FLUTTERWAVE_PLAN_LITE_ANNUAL=9002",
    ]
    assert len(fake.creates) == 3  # nothing after the failure
    assert "may already exist" in err
    assert "dashboard" in err and "dry run" in err.lower()
    assert KEY not in out and KEY not in err and "rejected" not in err


def test_reused_plans_are_printed_as_they_are_resolved_even_if_a_later_one_fails(capsys):
    fake = FakeFlutterwave(_all_existing()[:2], fail_post_number=1)
    code = script.main(["--apply"], transport=fake.transport())
    out, err = capsys.readouterr()
    assert code == 2
    assert out.splitlines() == [
        "FLUTTERWAVE_PLAN_LITE_MONTHLY=100",
        "FLUTTERWAVE_PLAN_LITE_ANNUAL=101",
    ]
    assert "may already exist" in err


def test_each_key_line_is_flushed_to_stdout_immediately(monkeypatch):
    """Not buffered until exit: a crash after the first create must not lose its line."""
    flushes: list[str] = []

    class Recorder:
        def __init__(self):
            self.text = ""

        def write(self, chunk):
            self.text += chunk
            return len(chunk)

        def flush(self):
            flushes.append(self.text)

    recorder = Recorder()
    monkeypatch.setattr(script.sys, "stdout", recorder)
    fake = FakeFlutterwave()
    assert script.main(["--apply"], transport=fake.transport()) == 0
    assert len(flushes) >= 6
    assert flushes[0] == "FLUTTERWAVE_PLAN_LITE_MONTHLY=9001\n"  # first line out right after create
    assert len(flushes[1].splitlines()) == 2


def test_main_page_cap_exits_2_with_no_key_in_the_output(capsys):
    fake = FakeFlutterwave(_all_existing()[:2], per_page=1, total_pages_override=500)
    code = script.main(["--apply"], transport=fake.transport())
    out, err = capsys.readouterr()
    assert code == 2
    assert "FLUTTERWAVE_PLAN_" not in out
    assert KEY not in out and KEY not in err
    assert fake.mutations == []


def test_main_mixed_apply_reuses_two_and_creates_four(capsys):
    existing = _all_existing()
    reused = [existing[1], existing[4]]  # Lite Yearly and Growth Monthly
    fake = FakeFlutterwave(reused)
    assert _run(["--apply"], fake) == 0
    out, err = capsys.readouterr()
    lines = out.splitlines()
    assert [line.split("=")[0] for line in lines] == list(EXPECTED)  # six, in settings order
    ids = dict(line.split("=") for line in lines)
    assert ids["FLUTTERWAVE_PLAN_LITE_ANNUAL"] == "101"
    assert ids["FLUTTERWAVE_PLAN_GROWTH_MONTHLY"] == "104"
    assert len(fake.creates) == 4 and len(fake.mutations) == 4
    assert len(set(ids.values())) == 6
    assert KEY not in out and KEY not in err


def test_a_matching_plan_without_an_id_is_a_clear_exit_not_a_keyerror(capsys):
    existing = _all_existing()
    del existing[0]["id"]
    fake = FakeFlutterwave(existing)
    code = script.main(["--apply"], transport=fake.transport())
    out, err = capsys.readouterr()
    assert code == 2
    assert out == ""
    assert "KeyError" not in err and "Traceback" not in err
    assert "no usable id" in err
    assert fake.mutations == []  # a plan exists: never create a duplicate over it


@pytest.mark.parametrize("bad_id", [None, "", "abc", True, "12 3"])
async def test_a_matching_plan_with_an_unusable_id_raises_provider_error(bad_id):
    existing = _all_existing()
    existing[2]["id"] = bad_id
    fake = FakeFlutterwave(existing)
    with pytest.raises(ProviderError):
        await script.ensure_plans(_provider(fake), apply=True)
    assert fake.mutations == []


def _transport_with_pages(pages):
    def handler(request):
        page = request.url.params.get("page", "1")
        return httpx.Response(200, json=pages[page])

    return httpx.MockTransport(handler)


@pytest.mark.parametrize(
    "meta",
    [
        {},
        {"page_info": {}},
        {"page_info": {"total_pages": "2"}},
        {"page_info": {"total_pages": None}},
    ],
)
async def test_list_plans_with_a_non_empty_page_and_no_total_pages_is_loud(meta):
    body = {"status": "success", "data": [{"id": 1}], "meta": meta}
    provider = FlutterwaveProvider(None, transport=_transport_with_pages({"1": body}))
    with pytest.raises(ProviderError):
        await provider.list_plans()


async def test_list_plans_empty_page_without_meta_is_just_an_empty_list():
    body = {"status": "success", "data": []}
    provider = FlutterwaveProvider(None, transport=_transport_with_pages({"1": body}))
    assert await provider.list_plans() == []


async def test_a_missing_total_pages_blocks_the_script_before_any_create(capsys):
    body = {"status": "success", "data": [{"id": 1, "name": "x"}]}  # no meta at all
    transport = _transport_with_pages({"1": body})
    code = await asyncio.to_thread(script.main, ["--apply"], transport=transport)
    out, err = capsys.readouterr()
    assert code == 2 and out == ""


@pytest.mark.parametrize(
    ("key", "mode"),
    [
        ("FLWSECK_TEST-abc123secretpart", "test"),
        ("FLWSECK-abc123secretpart-X", "live"),
        ("FLWSECK_abc123secretpart", "live"),
        ("garbage-abc123secretpart", "unknown"),
    ],
)
@pytest.mark.parametrize("flags", [[], ["--apply"]])
def test_main_states_the_key_mode_first_without_echoing_the_key(
    capsys, monkeypatch, key, mode, flags
):
    monkeypatch.setattr(settings, "FLUTTERWAVE_SECRET_KEY", key)
    fake = FakeFlutterwave()
    assert _run(flags, fake) == 0
    out, err = capsys.readouterr()
    assert err.splitlines()[0] == f"mode: {mode}"  # before any plan work is reported
    assert "abc123secretpart" not in out and "abc123secretpart" not in err
    assert key not in out and key not in err
