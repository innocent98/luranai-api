"""The SiteSpec contract, vendored from luran-sites (see `scripts/sync_site_contract.py`).

`validate.py` is the Python implementation of the contract's structure and cross rules and
`migrate.py` of its migrations; both are proven against the shared corpus by
`tests/site_builder/test_contract_parity.py`. The JSON Schemas in `schema/` are the single source of
truth for shapes, lengths, enums and URL patterns: this package never restates them.
"""

from app.site_builder.contract.migrate import LATEST_SCHEMA_VERSION, migrate_to_latest
from app.site_builder.contract.validate import (
    ContractError,
    brief_schema,
    parse_site_spec,
    site_spec_schema,
    validate_brief,
    validate_site_spec,
)

__all__ = [
    "LATEST_SCHEMA_VERSION",
    "ContractError",
    "brief_schema",
    "migrate_to_latest",
    "parse_site_spec",
    "site_spec_schema",
    "validate_brief",
    "validate_site_spec",
]
