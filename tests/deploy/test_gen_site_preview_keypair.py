"""scripts/gen_site_preview_keypair.py: the pair works with the API's own signing code, the files are private, and no key is printed."""

from __future__ import annotations

import importlib.util
import stat
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest

from app.core.config import settings
from app.site_builder import preview

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "gen_site_preview_keypair.py"
spec = importlib.util.spec_from_file_location("gen_site_preview_keypair", SCRIPT)
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)


def value(line: str, name: str) -> str:
    assert line.startswith(f"{name}=") and line.endswith("\n") and line.count("\n") == 1
    return line[len(name) + 1 :].strip()


def test_a_token_signed_by_the_api_code_verifies_with_the_generated_public_key(monkeypatch):
    private_line, public_line = gen.generate()
    private_value = value(private_line, gen.PRIVATE_NAME)
    public_value = value(public_line, gen.PUBLIC_NAME)
    assert "\n" not in private_value and "\n" not in public_value  # one line, newlines escaped
    assert private_value.startswith("-----BEGIN PRIVATE KEY-----\\n")
    assert public_value.startswith("-----BEGIN PUBLIC KEY-----\\n")

    monkeypatch.setattr(settings, "SITE_PREVIEW_PRIVATE_KEY", private_value)
    monkeypatch.setattr(settings, "SITE_PREVIEW_KEY_ID", "k1")
    monkeypatch.setattr(settings, "SITE_PREVIEW_TTL_SECONDS", 900)
    monkeypatch.setattr(
        preview, "subdomain_host", lambda slug: f"{slug}.staging-sites.example.test"
    )
    site = SimpleNamespace(id=uuid.uuid4(), slug="smoke-live", status="published")
    out = preview.mint(site, uuid.uuid4(), "/about", now=datetime.now(UTC))
    token = out["url"].split("pt=")[1]

    # the renderer reads PREVIEW_PUBLIC_KEY with `\n` escapes turned into newlines
    claims = jwt.decode(
        token,
        public_value.replace("\\n", "\n"),
        algorithms=["EdDSA"],
        audience=preview.AUDIENCE,
        issuer=preview.ISSUER,
    )
    assert claims["sub"] == str(site.id)
    assert jwt.get_unverified_header(token)["kid"] == "k1"


def test_the_two_files_are_mode_600_in_a_700_directory_and_nothing_secret_is_printed(
    tmp_path, capsys
):
    out = tmp_path / "keys"
    assert gen.main(["--out-dir", str(out)]) == 0
    printed = capsys.readouterr().out
    private_file, public_file = out / gen.PRIVATE_FILE, out / gen.PUBLIC_FILE
    for f in (private_file, public_file):
        assert stat.S_IMODE(f.stat().st_mode) == 0o600
    assert stat.S_IMODE(out.stat().st_mode) == 0o700
    assert str(private_file) in printed and str(public_file) in printed and "k1" in printed
    for f in (private_file, public_file):
        body = value(f.read_text(), f.read_text().split("=")[0])
        assert body not in printed and body.split("\\n")[1] not in printed


def test_it_never_overwrites_a_key_file(tmp_path):
    assert gen.main(["--out-dir", str(tmp_path)]) == 0
    before = (tmp_path / gen.PRIVATE_FILE).read_text()
    assert gen.main(["--out-dir", str(tmp_path)]) == 2
    assert (tmp_path / gen.PRIVATE_FILE).read_text() == before


def test_it_refuses_a_directory_inside_a_git_checkout(tmp_path):
    (tmp_path / ".git").mkdir()
    assert gen.main(["--out-dir", str(tmp_path / "keys")]) == 2
    assert not (tmp_path / "keys").exists()


@pytest.mark.parametrize("kid", ["", "a b", "k1;rm", "x" * 41])
def test_a_bad_key_id_is_refused(tmp_path, kid):
    assert gen.main(["--out-dir", str(tmp_path / "k"), "--kid", kid]) == 2
