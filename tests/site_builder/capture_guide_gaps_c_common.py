"""Shared recorder for the `capture_guide_gaps_c_*.py` scripts (not collected by CI).

Every capture goes into a `gaps/` sub-folder (or `site-bundle-errors/`): the older capture scripts delete
`*.json` in their own folder when rerun, and `test_chat_api_contract.py` reads `site-chat/*.json`.
Ids are replaced by labels (or `<uuid>`), site hosts by `mama-tolu.sites.test`
(`mama-tolu--secure.sites.test` for the secure one), keys by placeholders.
"""

import json
import re
from pathlib import Path

CAPTURES = Path(__file__).resolve().parents[2] / "docs" / "fe-integration-captures"
UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
HOST_RE = re.compile(r"\b[a-z0-9-]+?(--secure)?\.sites\.test\b")


class Recorder:
    def __init__(self, folder: str) -> None:
        self.out = CAPTURES / folder
        self.refs: dict[str, str] = {}

    def ref(self, value, label: str) -> None:
        self.refs[str(value)] = label

    def _scrub(self, doc):
        text = json.dumps(doc, indent=2, ensure_ascii=False)
        for real, shown in self.refs.items():
            text = text.replace(real, shown)
        text = UUID_RE.sub("<uuid>", text)
        text = HOST_RE.sub(r"mama-tolu\1.sites.test", text)
        text = re.sub(r"pk_live_[A-Za-z0-9_-]{8,}", "pk_live_<placeholder>", text)
        text = re.sub(r"pt=[A-Za-z0-9_.-]+", "pt=<redacted-token>", text)
        text = re.sub(r"\blo-[0-9a-f]{32}\b", "lo-<reference>", text)
        return json.loads(text)

    def save(self, name, method, path, response=None, *, body=None, note=None, request=None,
             status=None, headers=None):  # fmt: skip
        """`request` is the request body; `body`/`status` replace a response (for derived records)."""
        keep = {}
        if response is not None:
            status = response.status_code if status is None else status
            if body is None:
                try:
                    body = response.json() if response.content else None
                except ValueError:
                    body = response.text
            keep = {k: v for k, v in response.headers.items() if k.lower() == "retry-after"}
        doc = {
            "request": {
                "method": method,
                "path": path,
                **({"headers": headers} if headers else {}),
                **({"body": request} if request is not None else {}),
            },
            "response": {"status": status, "body": body, **({"headers": keep} if keep else {})},
            **({"note": note} if note else {}),
        }
        self.out.mkdir(parents=True, exist_ok=True)
        doc = self._scrub(doc)
        (self.out / f"{name}.json").write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
        shown = json.dumps(doc["response"]["body"], ensure_ascii=False)
        print(f"--- {name} {status} {keep or ''}\n{shown[:900]}")
        return response
