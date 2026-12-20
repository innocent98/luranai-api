"""Vendor the SiteSpec contract from the luran-sites repository.

    python scripts/sync_site_contract.py /path/to/luran-sites            # copy + write SOURCE.json
    python scripts/sync_site_contract.py /path/to/luran-sites --check    # fail if the vendored copy differs
    python scripts/sync_site_contract.py --verify                        # hashes in SOURCE.json match the files

What is copied (nothing else, never edited by hand):

* `schema/*.json`              -> `app/site_builder/contract/schema/`  (the JSON Schemas the validator reads)
* `fixtures/contract/**`       -> `tests/site_builder/contract_corpus/` (the shared proof corpus)
* `schema/bundle-v1.schema.json` -> `app/site_builder/contract/schema/` (the chat-first bundle contract)
* `fixtures/bundles/**`        -> `tests/site_builder/bundle_corpus/`   (its shared proof corpus)

`SOURCE.json` records the luran-sites commit (and tag, once `contract-v1` exists) plus a sha256 for every
copied file, so a drifted or hand-edited file is caught by `tests/site_builder/test_contract_vendoring.py`.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_DST = ROOT / "app" / "site_builder" / "contract" / "schema"
CORPUS_DST = ROOT / "tests" / "site_builder" / "contract_corpus"
BUNDLE_CORPUS_DST = ROOT / "tests" / "site_builder" / "bundle_corpus"
SOURCE_FILE = ROOT / "app" / "site_builder" / "contract" / "SOURCE.json"
SCHEMAS = (
    "site-spec.schema.json",
    "brief.schema.json",
    "edit-ops.schema.json",
    # The renderer's read API (docs/public-api.md): the API's responses are tested against these.
    "public-api-by-host.schema.json",
    "public-api-bound.schema.json",
    "public-api-revalidate.schema.json",
    "bundle-v1.schema.json",
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git(repo: Path, *args: str) -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def _plan(src: Path) -> dict[Path, Path]:
    """destination file -> source file for everything that is vendored."""
    plan: dict[Path, Path] = {}
    for name in SCHEMAS:
        plan[SCHEMA_DST / name] = src / "schema" / name
    corpus = src / "fixtures" / "contract"
    for f in sorted(p for p in corpus.rglob("*") if p.is_file()):
        plan[CORPUS_DST / f.relative_to(corpus)] = f
    bundles = src / "fixtures" / "bundles"
    for f in sorted(p for p in bundles.rglob("*") if p.is_file()):
        plan[BUNDLE_CORPUS_DST / f.relative_to(bundles)] = f
    return plan


def _hashes() -> dict[str, str]:
    out: dict[str, str] = {}
    for base in (SCHEMA_DST, CORPUS_DST, BUNDLE_CORPUS_DST):
        if not base.exists():
            continue
        for f in sorted(p for p in base.rglob("*") if p.is_file()):
            out[str(f.relative_to(ROOT))] = _sha(f)
    return out


def verify() -> list[str]:
    """Problems between SOURCE.json and the files on disk (empty = consistent)."""
    recorded = json.loads(SOURCE_FILE.read_text())["files"]
    actual = _hashes()
    problems = [f"changed: {k}" for k in recorded if k in actual and recorded[k] != actual[k]]
    problems += [f"missing: {k}" for k in recorded if k not in actual]
    problems += [f"unrecorded: {k}" for k in actual if k not in recorded]
    return problems


def main(argv: list[str]) -> int:
    if "--verify" in argv:
        problems = verify()
        print("\n".join(problems) or "vendored contract matches SOURCE.json")
        return 1 if problems else 0
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    src = Path(args[0]).resolve()
    if not (src / "schema" / "site-spec.schema.json").exists():
        print(f"{src} is not a luran-sites checkout (no schema/site-spec.schema.json)")
        return 2
    plan = _plan(src)
    if "--check" in argv:
        drift = [
            str(dst.relative_to(ROOT))
            for dst, s in plan.items()
            if not dst.exists() or _sha(dst) != _sha(s)
        ]
        extra = [k for k in _hashes() if ROOT / k not in plan]
        print("\n".join([f"differs: {d}" for d in drift] + [f"not upstream: {e}" for e in extra]))
        return 1 if drift or extra else 0
    for base in (SCHEMA_DST, CORPUS_DST, BUNDLE_CORPUS_DST):
        if base.exists():
            shutil.rmtree(base)
    for dst, s in plan.items():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(s, dst)
    tag = _git(src, "describe", "--tags", "--exact-match", "HEAD")
    SOURCE_FILE.write_text(
        json.dumps(
            {
                "repository": "innocent98/luran-sites",
                "commit": _git(src, "rev-parse", "HEAD"),
                "tag": tag or None,
                "note": (
                    "Vendored from the tag."
                    if tag
                    else "Vendored from a branch commit: re-sync from tag contract-v1 once it exists."
                ),
                "synced_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "files": _hashes(),
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    print(f"vendored {len(plan)} files from {src} ({_git(src, 'rev-parse', '--short', 'HEAD')})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
