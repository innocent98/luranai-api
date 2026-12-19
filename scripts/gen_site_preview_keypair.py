#!/usr/bin/env python3
"""Generate the Ed25519 key pair that signs and verifies site-preview tokens (editor iframe).

    poetry run python scripts/gen_site_preview_keypair.py --out-dir <a directory OUTSIDE any git checkout> [--kid k1]

Writes two files, each mode 600, each ONE line that can be appended to the encrypted staging env as it is:

    site-preview-private.env   SITE_PREVIEW_PRIVATE_KEY=<PKCS8 PEM, newlines written as \\n>   (the API signs with this; never leaves the API's env)
    site-preview-public.env    SITE_PREVIEW_PUBLIC_KEY=<SPKI PEM, newlines written as \\n>      (the renderer verifies with this; not secret)

Formats are exactly what the code reads: app/site_builder/preview.py `_private_key()` (PEM, `\\n` escapes allowed, Ed25519 only) and the
renderer's src/api/preview-token.ts (`PREVIEW_PUBLIC_KEY`, one PEM, `\\n` escapes allowed). scripts/deploy_renderer_staging.sh hands the
public key to the renderer as PREVIEW_PUBLIC_KEY.

It prints only the two file paths and the key id, never a key. It refuses to overwrite a file, creates the directory with mode 700,
and refuses a directory inside a git checkout (so the private key cannot be committed by accident). Delete the files once the values
are in the encrypted env. The key id (`SITE_PREVIEW_KEY_ID`, default `k1`) is not secret: set it in the env too if you change it.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

PRIVATE_NAME = "SITE_PREVIEW_PRIVATE_KEY"
PUBLIC_NAME = "SITE_PREVIEW_PUBLIC_KEY"
PRIVATE_FILE = "site-preview-private.env"
PUBLIC_FILE = "site-preview-public.env"
KID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def env_line(name: str, pem: str) -> str:
    """`NAME=<PEM on one line, newlines as backslash-n>\\n`: the form both sides accept."""
    return f"{name}={pem.strip().replace(chr(10), chr(92) + 'n')}\n"


def generate() -> tuple[str, str]:
    """(private line, public line) of a fresh pair."""
    key = Ed25519PrivateKey.generate()
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    public = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    return env_line(PRIVATE_NAME, private), env_line(PUBLIC_NAME, public)


def inside_git_checkout(path: Path) -> bool:
    return any((p / ".git").exists() for p in [path, *path.parents])


def write_private_file(path: Path, content: str) -> None:
    """Create `path` (never overwrite) with mode 600 from the first byte."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(content)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--out-dir", required=True, help="where to write the two files (outside any git checkout)"
    )
    ap.add_argument(
        "--kid",
        default="k1",
        help="key id the API puts in each token (SITE_PREVIEW_KEY_ID), default k1",
    )
    args = ap.parse_args(argv)
    if not KID_RE.match(args.kid):
        print("ERROR: --kid must be 1 to 40 letters, digits, '_' or '-'", file=sys.stderr)
        return 2
    out = Path(args.out_dir).expanduser().resolve()
    if inside_git_checkout(out):
        print(
            f"ERROR: {out} is inside a git checkout; choose a directory outside it so the key cannot be committed",
            file=sys.stderr,
        )
        return 2
    private_path, public_path = out / PRIVATE_FILE, out / PUBLIC_FILE
    if private_path.exists() or public_path.exists():
        print(
            "ERROR: a key file already exists there; refusing to overwrite (move or delete it first)",
            file=sys.stderr,
        )
        return 2
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    private_line, public_line = generate()
    write_private_file(private_path, private_line)
    write_private_file(public_path, public_line)
    print(f"private (secret, API only): {private_path}")
    print(f"public  (renderer):         {public_path}")
    print(f"key id: {args.kid}  (SITE_PREVIEW_KEY_ID={args.kid}; the API's default is k1)")
    print(
        "Add the two lines to the encrypted staging env, add SITE_PREVIEW_FRAME_ANCESTORS, then delete both files."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
