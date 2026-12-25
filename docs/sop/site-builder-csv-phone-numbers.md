# Site Builder CSV export: phone numbers and negative numbers are not mangled

**What shipped.** The spreadsheet-injection guard (`_csv_cell`, PR #318) no longer writes `+234 801 234 5678` as `'+234 801 234 5678` in the owner's CSV exports (form inbox and orders). A plain international phone number and a plain negative number are exported as typed; everything a spreadsheet could run is still defused. Branch `fix/csv-phone-numbers`, PR into `develop` (not merged). No migration, route or response shape changed.

## Why
`_csv_cell` prefixed an apostrophe to every cell whose first character is `=`, `+`, `-` or `@`. Safe, but every Nigerian phone number typed with its country code (`+234...`) showed as `'+234...` in the file the owner opens in Excel or Sheets. The orders export had already worked around it for the buyer phone only (`orders._phone_cell`, a private regex, written with `^...$`, where `$` also matches before a trailing newline). The form inbox export (`collections.export_csv`) had no exemption, so form phone fields were mangled. Noted as a follow-up in `site-builder-naming-checkout.md` and `site-bundle-form-intake.md`.

## The exact rule (`app/site_builder/collections.py`, `_csv_cell`)
The cell text is first built from the value (`None` is empty, `True`/`False` are `yes`/`no`, anything else `str()`). Then, in order:

| # | Test on the whole cell | Result |
|---|---|---|
| 1 | Matches `\+[0-9][0-9 ()\-.]*` completely (`fullmatch`): `+`, one ASCII digit, then only ASCII digits, spaces, dashes, parentheses, dots | exported **as typed** (plain phone number) |
| 2 | Matches `-[0-9]+(\.[0-9]+)?` completely: `-`, ASCII digits, at most one decimal point | exported **as typed** (plain negative number) |
| 3 | Starts with TAB or CARRIAGE RETURN, or its first non-whitespace character is `=`, `+`, `-` or `@` | leading `'` (defused) |
| 4 | anything else | as typed |

Because the match is on the whole cell, nothing can follow the number: `+234|x`, `+234!A0`, `+1+1`, `+SUM(1)`, `-2+3`, `-5%`, `-1.2.3`, `-SUM(A1)`, `+234\n=1+1` all fail rows 1 and 2 and are defused by row 3. Exempt shapes contain no operator, letter, reference, quote, `|` or `!` (the DDE lead-in), so a spreadsheet cannot run them.

| Decision | Why |
|---|---|
| **`-2+3` stays defused** (a minus followed by a formula-like body). Only a lone number is exempt | `-2+3` is an expression a spreadsheet evaluates; a cell that is only a number is not. Rejected: exempting any `-` followed by digits (would let `-2+3` and `-1-1` through) |
| **A phone written with `-` between digit groups (`+234-801-234-5678`) is exempt** | It is the common way people type numbers. In a spreadsheet it can evaluate as arithmetic (a harmless number), never as a function, reference or command: the worst case is a display change, not code execution |
| **ASCII digits only** (`[0-9]`, never `\d`) | `\d` also matches Arabic-Indic and full-width digits; staying ASCII keeps the exemption to what we have tested. `+٢٣٤...` stays defused (conservative) |
| **No leading whitespace allowed** | ` +2348012345678` and `\t+2348...` keep the apostrophe, as before: the guard's whitespace rule is deliberately conservative |
| **One guard for forms and orders.** The orders-only `_phone_cell` and its regex are removed; the buyer phone goes through `_csv_cell` | One rule, one place; the old regex used `$` (matches before a trailing newline), the new one uses `fullmatch` |
| **No per-field type awareness** (e.g. only exempt fields typed `phone`) | The rule is about what the text can do in a spreadsheet, not what the field is called; a custom form field named `contact` holding a phone number is covered too |

Unicode look-alikes: full-width `＝` `＋` `＠`, the minus sign `−` (U+2212) and the Greek question mark `;` are not formula leads in Excel, LibreOffice or Google Sheets, so they were never defused and still are not (they are in the "as typed" test table so a future change cannot silently start treating them differently).

## What's involved
| Path | Change |
|---|---|
| `app/site_builder/collections.py` | `_PLAIN_PHONE`, `_PLAIN_NEGATIVE`, `_csv_cell` (shared by the form inbox export and the orders export) |
| `app/site_builder/orders.py` | removed `_PLAIN_PHONE`, `_phone_cell` and the `re` import; buyer phone uses `_csv_cell` |
| `tests/site_builder/test_site_orders.py` | table-driven: `HOSTILE_CELLS` (+23 hostile samples), `CLEAN_CELLS` (+5 look-alikes), new `PLAIN_NUMBER_CELLS` (12 safe numbers), and a real `csv.writer`/`csv.reader` round trip |
| `tests/site_builder/test_bundle_form_intake.py` | the form export keeps `+2348012345679` unmangled and still defuses the formula address |
| `docs/sop/site-payments.md`, `site_builder_collections.md`, `site-builder-naming-checkout.md`, `site-bundle-form-intake.md` | stale statements corrected |

## Verification
Run locally (bounded, project toolchain): `poetry run ruff check app/`, `poetry run black --check app/` (clean); `pytest tests/site_builder/test_site_orders.py -k "hostile or clean_cell or plain_number or handles_none"`: **65 passed** (every hostile, clean and plain-number sample, and the csv round trip). Not run locally (needs scratch Postgres and Redis; the Docker daemon was not running): the DB-backed export tests in `test_site_orders.py` and `test_bundle_form_intake.py`; CI runs them.

## Operate / roll back
Nothing to deploy beyond the normal API recreate. Revert the PR to restore the old (always-apostrophe) behaviour. Cells already exported are files the owner holds; nothing is stored differently.

## Follow-ups
* A phone typed with a leading space still gets the apostrophe (see above); trim phone fields on input if that shows up in real exports.
* A defused cell shows the apostrophe literally in a CSV opened in a spreadsheet; that is the price of the guard for real formula-like text.
