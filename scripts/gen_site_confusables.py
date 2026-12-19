"""Regenerate app/site_builder/_confusables.py from Unicode's UTS #39 confusables.txt.

    curl -o confusables.txt https://www.unicode.org/Public/security/latest/confusables.txt
    python scripts/gen_site_confusables.py confusables.txt

Keeps only single non-ASCII characters whose skeleton is plain ASCII letters/digits (so Cyrillic "а"
becomes "a", Greek capital Beta "Β" becomes "B", "rn"-style pairs stay as two letters). The data is
Unicode's, under the Unicode terms of use; the version is recorded in the generated file.
"""

import re
import sys

src = open(sys.argv[1], encoding="utf-8-sig").read()
version = re.search(r"# Version: (\S+)", src).group(1)
entries: dict[int, str] = {}
for line in src.splitlines():
    if not line or line.startswith("#"):
        continue
    parts = line.split("#")[0].split(";")
    if len(parts) < 2:
        continue
    source, target = parts[0].split(), parts[1].split()
    if len(source) != 1:
        continue
    cp = int(source[0], 16)
    text = "".join(chr(int(t, 16)) for t in target)
    if cp < 128 or not re.fullmatch(r"[A-Za-z0-9]+", text):
        continue
    entries[cp] = text
body = "\n".join(f"{cp:X}:{entries[cp]}" for cp in sorted(entries))
out = f'''"""Look-alike characters -> the ASCII letters/digits they imitate. GENERATED, do not edit.

Source: Unicode UTS #39 confusables.txt, version {version} (https://www.unicode.org/Public/security/).
Regenerate with scripts/gen_site_confusables.py. {len(entries)} entries.
"""

_RAW = """
{body}
"""

CONFUSABLES: dict[int, str] = {{
    int(cp, 16): target for cp, target in (line.split(":") for line in _RAW.split())
}}
'''
open("app/site_builder/_confusables.py", "w", encoding="utf-8").write(out)
print(version, len(entries))
