"""Which hostnames may be claimed as a custom domain. Every refusal is a flat 422 `{code, message}`.

This is the gate in front of `site_domains`: nothing is written for a name that fails it. It decides
only whether a NAME is acceptable; whether the tenant owns it is the DNS proof (`domains.check`).

Refused, and the code the owner sees:

| code                    | what                                                                          |
|-------------------------|-------------------------------------------------------------------------------|
| `domain_invalid`        | not a hostname: empty, a URL, a path, a port, an address, an unknown TLD        |
| `domain_wildcard`       | `*.example.com`: one name per claim, wildcards are never bound                  |
| `domain_internal`       | `localhost`, `*.local`, `*.internal`, `*.test`...: names with no public meaning |
| `domain_public_suffix`  | a public suffix itself (`co.uk`, `github.io`): nobody owns it                   |
| `domain_reserved`       | the sites domain and its subdomains, Luran's own domains, a brand impersonation |
| `domain_idn_unsafe`     | hidden characters or a label mixing alphabets (the classic look-alike domain)  |
| `domain_secure_reserved` | `secure.<domain>` (set up beside the main address) and `<name>--secure.<domain>`|

Punycode: the name is normalised to its ASCII form (`xn--...`) before anything is stored, so the
unique index and the renderer's host lookup compare one spelling. An IDN label is allowed when it is
a single honest alphabet (Latin with diacritics for Yoruba names, for example) and does not read as a
well-known bank, payment or government brand once Unicode's confusables table has been applied.
"""

from __future__ import annotations

import re
from functools import lru_cache
from urllib.parse import urlparse
from uuid import UUID

import idna
import tldextract

from app.core.config import settings
from app.site_builder import brands, dns_check
from app.site_builder.errors import SiteError
from app.site_builder.hosts import base_domain, normalise_host, on_platform_domain

# Last labels that never name a public site, whatever the TLD list says.
INTERNAL_TLDS = frozenset(
    {
        "local",
        "localhost",
        "localdomain",
        "internal",
        "intranet",
        "lan",
        "home",
        "corp",
        "private",
        "test",
        "invalid",
        "onion",
        "arpa",
        "example",
        "alt",
    }
)
_LABEL_WILDCARD = re.compile(r"(^|\.)\*")
# `secure.<domain>` will serve checkout and sign-in; owners publish its record with the main one.
SECURE_LABEL = "secure"


@lru_cache(maxsize=1)
def _icann() -> tldextract.TLDExtract:
    # suffix_list_urls=(): the snapshot bundled with the package. A request must never fetch a list.
    return tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)


@lru_cache(maxsize=1)
def _with_private() -> tldextract.TLDExtract:
    return tldextract.TLDExtract(
        suffix_list_urls=(), cache_dir=None, include_psl_private_domains=True
    )


def reserved_domains() -> set[str]:
    """Names (and their subdomains) that are Luran's own and never a tenant's."""
    names = {n.strip().strip(".").lower() for n in (settings.SITE_DOMAIN_RESERVED or "").split(",")}
    for url in (
        settings.FRONTEND_URL,
        settings.CUSTOMER_FRONTEND_URL,
        settings.FRONTEND_DOC_URL,
        settings.SERVER_HOST,
    ):
        host = urlparse(url).hostname if url else None
        if host:
            names.add(host.lower())
    names.discard("")
    names.discard("localhost")  # a dev frontend is not a reason to refuse a real name
    base = base_domain()
    if base:
        names.add(base)
    if dns_check.target_host():
        names.add(dns_check.target_host())  # the CNAME target is ours
    return names


def is_reserved(host: str) -> bool:
    return on_platform_domain(host) or any(
        host == name or host.endswith("." + name) for name in reserved_domains()
    )


def apex_of(host: str) -> bool:
    """Is `host` the registrable domain itself (`example.com`, `example.co.uk`)? An apex name cannot
    carry a CNAME, so it is pointed with A/AAAA records or an ALIAS/ANAME."""
    ext = _icann().extract_str(host)
    return bool(ext.suffix) and bool(ext.domain) and not ext.subdomain


def secure_hostname(hostname: str) -> str:
    """The `secure.` name that goes with `hostname`: beside `www`, under any other name."""
    # Only a `www` ABOVE the registrable name is dropped: in `www.com` (or `www.github.io`) it is the
    # name itself, and `secure.com` belongs to somebody else.
    above = _with_private().extract_str(hostname).subdomain
    return f"{SECURE_LABEL}.{hostname.removeprefix('www.') if above else hostname}"


def _fail(status: int, code: str, message: str) -> SiteError:
    return SiteError(status, code, message)


def clean(raw: str | None, tenant_id: UUID | str | None = None) -> str:
    """The normalised hostname for `raw`, or a `SiteError` saying why it cannot be claimed."""
    if not raw or not isinstance(raw, str) or not raw.strip():
        raise _fail(
            422, "domain_invalid", "Enter the domain you want to use, like www.example.com."
        )
    text = raw.strip()
    if _LABEL_WILDCARD.search(text):
        raise _fail(
            422,
            "domain_wildcard",
            "Wildcard domains are not supported. Add each address (for example www.example.com) on its own.",
        )
    if brands.unsafe_text(
        text
    ):  # checked on what was typed: IDNA would quietly drop hidden characters
        raise _fail(
            422,
            "domain_idn_unsafe",
            "That domain mixes alphabets or hides characters, which is how look-alike domains are "
            "made. Use a domain written in one alphabet.",
        )
    host = normalise_host(text)
    if host is None:
        raise _fail(
            422,
            "domain_invalid",
            "That is not a valid domain name. Enter only the domain, like www.example.com "
            "(no https://, path, port or spaces).",
        )
    if is_reserved(host):
        raise _fail(
            422,
            "domain_reserved",
            "That domain belongs to the platform and cannot be used for a site.",
        )
    if host.rsplit(".", 1)[-1] in INTERNAL_TLDS:
        raise _fail(422, "domain_internal", "That name is not a public domain.")
    ext = _icann().extract_str(host)
    if not ext.suffix:
        raise _fail(422, "domain_invalid", "That domain does not end in a registered extension.")
    if not _with_private().extract_str(host).domain:
        raise _fail(
            422,
            "domain_public_suffix",
            "That is a shared extension, not a domain anyone owns. Use your own domain name.",
        )
    unicode_host = _to_unicode(host)
    if any(brands.unsafe_text(label) for label in unicode_host.split(".")):
        raise _fail(
            422,
            "domain_idn_unsafe",
            "That domain mixes alphabets or hides characters, which is how look-alike domains are "
            "made. Use a domain written in one alphabet.",
        )
    # An address that reads as a bank, payment app or government body is refused like a slug is.
    # What identifies the site is the part left of the extension.
    identity = ".".join(p for p in (ext.subdomain, ext.domain) if p)
    readable = _to_unicode(identity).replace(".", "-") if identity else ""
    if not brands.exempt(tenant_id) and (
        brands.has_financial_word(readable) or brands.find(readable, lead=True)
    ):
        raise _fail(
            422,
            "domain_reserved",
            "That domain reads as a well-known bank, payment or government name. "
            "If it really is yours, contact support.",
        )
    # `secure.` only under a domain: the apex `secure.com` is somebody's ordinary business name.
    # `--secure` anywhere first: the renderer serves nothing but checkout on such a host.
    first = host.split(".", 1)[0]
    if first.endswith(f"--{SECURE_LABEL}") or (first == SECURE_LABEL and not apex_of(host)):
        raise _fail(
            422,
            "domain_secure_reserved",
            "Add your main address (for example www.yourbusiness.com). "
            "The secure. address is set up with it.",
        )
    return host


def _to_unicode(host: str) -> str:
    try:
        return idna.decode(host)
    except (idna.IDNAError, UnicodeError):
        return host
