"""Site slugs: the platform-wide subdomain label (`<slug>.<sites-domain>`).

Rules (also the contract's `SiteSpec.slug`): 3 to 40 characters, lower-case letters, digits and single
hyphens, starting and ending with a letter or digit. Double hyphens are refused (`xn--` is the
punycode prefix and `--` has no use in a brand name). A slug is unique across all tenants, never on
the reserved list, and never contains a protected brand token (a free site must not be able to be
`paypal-login`). Impersonation beyond exact tokens is the abuse stream's job. Nor may a slug start
`secure-` or end `-secure`: it would read as another shop's `<slug>--secure` checkout host.
"""

import re
import secrets
import unicodedata
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models.site import (
    ReportStatus,
    Site,
    SiteReport,
    SiteRetiredSlug,
    SiteSlugAlias,
    SiteStatus,
)
from app.site_builder import brands
from app.site_builder.errors import SiteError

MIN_LEN = 3
MAX_LEN = 40
# A deleted site's address stays unavailable to everyone but its former tenant (subdomain-takeover
# hold, see SiteRetiredSlug): for good if it was ever published (old links and QR codes outlive the
# site), for this long if it never went live.
NEVER_PUBLISHED_QUARANTINE = timedelta(days=30)
_SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9]|-(?!-))*[a-z0-9]$")

# Whole-slug matches: infrastructure, product and routing names.
RESERVED_SLUGS = frozenset("""
    www web www1 www2 api app apps admin administrator root dashboard console portal panel
    mail email smtp imap pop pop3 mx ns ns1 ns2 dns ftp sftp ssh vpn cdn static assets asset media
    img images files download downloads upload uploads status health healthz ping metrics monitor
    support help helpdesk contact about blog news docs documentation developer developers dev
    test testing staging stage preview previews demo sandbox beta alpha prod production internal
    login signin sign-in signup sign-up register logout auth oauth sso account accounts billing
    payment payments pay checkout invoice invoices pricing plans store shop sites site sitebuilder
    builder editor widget widgets chat embed webhook webhooks callback callbacks redirect go secure
    privacy terms legal security abuse report reports takedown postmaster hostmaster webmaster
    noreply no-reply localhost null undefined void
    """.split())


def validate_slug(slug: str) -> str | None:
    """None when `slug` can be used, otherwise a stable reason code."""
    if len(slug) < MIN_LEN:
        return "too_short"
    if len(slug) > MAX_LEN:
        return "too_long"
    if not _SLUG_RE.match(slug):
        return "invalid_characters"
    if slug in RESERVED_SLUGS or slug.startswith("secure-") or slug.endswith("-secure"):
        return "reserved"
    # System words stay on the whole-word list above. Brand names go through the same policy as a
    # site name (app/site_builder/brands.py): "kuda-kitchen" is an address, "kudabank-login",
    # "opaypos", "firsrefund" and "paypal-checkout" are not.
    # A bank, payment or government brand as a word of the address is refused outright (an address is
    # what visitors trust); everything else follows the name policy.
    if brands.has_financial_word(slug) or brands.find(slug, lead=True):
        return "reserved"
    return None


def slugify(text: str) -> str:
    """A best-effort slug candidate from a business name ("Mama Nkechi's Kitchen" -> "mama-nkechis-kitchen")."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    folded = folded.replace("'", "").replace("\u2019", "")
    folded = re.sub(r"[^a-z0-9]+", "-", folded).strip("-")
    if len(folded) > MAX_LEN:
        # A long name is cut at a word boundary when that keeps most of it, never in the middle of a word
        # ("the-very-long-..." not "the-very-lo"); one very long word is simply cut.
        cut = folded[:MAX_LEN]
        boundary = folded[MAX_LEN] == "-"
        head = cut if boundary else cut.rpartition("-")[0]
        folded = head if len(head) >= MAX_LEN // 2 else cut
    return folded.rstrip("-")


def _aware(moment: datetime) -> datetime:
    return (
        moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment
    )  # SQLite hands back naive


def is_taken(
    db: Session, slug: str, tenant_id: UUID | None = None, site_id: UUID | None = None
) -> bool:
    """In use by a site, still redirecting for a renamed site, or retired after its site was deleted.

    `tenant_id` is the tenant asking: it may reclaim an address it used to hold. `site_id` is the
    site asking (a rename): it may take back its OWN previous address while that still redirects. A
    redirecting address is never available to another site, not even another site of the same tenant
    (the owner can release it first, `addresses.release`). With no tenant (None) every hold counts.
    """
    if db.execute(select(Site.id).where(Site.slug == slug)).first() is not None:
        return True
    alias = db.execute(
        select(SiteSlugAlias.site_id, SiteSlugAlias.expires_at).where(SiteSlugAlias.slug == slug)
    ).first()
    if alias is not None and (site_id is None or alias.site_id != site_id):
        if _aware(alias.expires_at) > datetime.now(UTC):
            return True
        # An expired address of a site that is reported or suspended is not released either: a report that
        # arrives after the rename must not be wiped by the clock (the takeover this hold exists to stop).
        owner = db.get(Site, alias.site_id)
        if owner is not None and address_locked(db, owner):
            return True
    hold = db.execute(
        select(
            SiteRetiredSlug.former_tenant_id,
            SiteRetiredSlug.reserved_until,
            SiteRetiredSlug.abuse_hold,
        ).where(SiteRetiredSlug.slug == slug)
    ).first()
    if hold is None:
        return False
    former_tenant_id, reserved_until, abuse_hold = hold
    if (
        abuse_hold
    ):  # deleted with open or actioned reports: not even its former tenant may reclaim it
        return True
    if former_tenant_id == tenant_id:
        return False
    if reserved_until is None:  # published at some point: reserved for good
        return True
    return _aware(reserved_until) > datetime.now(UTC)


def hold(
    db: Session,
    slug: str,
    tenant_id: UUID,
    *,
    ever_published: bool,
    until: datetime | None,
    reported: bool,
) -> None:
    """Create or strengthen the retired-slug hold on `slug` (`until` None = held for good)."""
    row = db.execute(
        select(SiteRetiredSlug).where(SiteRetiredSlug.slug == slug)
    ).scalar_one_or_none()
    if row is None:
        db.add(
            SiteRetiredSlug(
                slug=slug,
                former_tenant_id=tenant_id,
                ever_published=ever_published,
                reserved_until=until,
                abuse_hold=reported,
            )
        )
        return
    # Reclaimed and retired again: a permanent hold never gets weaker.
    permanent = (until is None and ever_published) or (
        row.ever_published and row.reserved_until is None
    )
    row.former_tenant_id = tenant_id
    row.ever_published = ever_published or row.ever_published
    row.reserved_until = None if permanent else until
    row.abuse_hold = row.abuse_hold or reported


def address_locked(db: Session, site: Site) -> bool:
    """Is every address of this site kept out of anyone else's hands? True when it is suspended or reported (open
    or actioned): the one predicate behind `is_taken`'s expired-alias rule, `addresses.rename`/`release` and
    `retire_slug`, so no path frees what another one holds."""
    return site.status == SiteStatus.SUSPENDED or has_open_reports(db, site)


def _owned_by_another_site(db: Session, slug: str, site: Site) -> bool:
    """A live site other than `site` has the address now: it needs no hold (and must not get one)."""
    return (
        db.execute(select(Site.id).where(Site.slug == slug, Site.id != site.id)).first() is not None
    )


def has_open_reports(db: Session, site: Site) -> bool:
    """Does the site have open or actioned abuse reports? Such a site's addresses are never freed for others."""
    return (
        db.execute(
            select(SiteReport.id)
            .where(
                SiteReport.site_id == site.id,
                SiteReport.status.in_((ReportStatus.OPEN, ReportStatus.ACTIONED)),
            )
            .limit(1)
        ).first()
        is not None
    )


def retire_slug(db: Session, site: Site) -> None:
    """Hold a deleted site's address. Call before the site row is removed.

    Ever published: reserved for good. Never published: quarantined for 30 days. Either way only the
    former tenant may take it again. The site's redirecting old addresses are held too, until the
    moment each would have stopped redirecting (their links and QR codes live on until then).
    """
    ever_published = site.published_at is not None
    reported = address_locked(db, site)
    until = None if ever_published else datetime.now(UTC) + NEVER_PUBLISHED_QUARANTINE
    hold(
        db, site.slug, site.tenant_id, ever_published=ever_published, until=until, reported=reported
    )
    now = datetime.now(UTC)
    for alias in db.execute(
        select(SiteSlugAlias).where(SiteSlugAlias.site_id == site.id)
    ).scalars():
        if _owned_by_another_site(db, alias.slug, site):
            continue  # an expired row whose address a new site took: nothing of ours to hold
        if _aware(alias.expires_at) > now:
            hold(
                db,
                alias.slug,
                site.tenant_id,
                ever_published=True,
                until=_aware(alias.expires_at),
                reported=reported,
            )
        elif reported:  # expired, but the site is reported: never free
            hold(db, alias.slug, site.tenant_id, ever_published=True, until=None, reported=True)
    db.execute(delete(SiteSlugAlias).where(SiteSlugAlias.site_id == site.id))
    db.flush()


def brand_words(slug: str) -> list[str]:
    """The words of `slug` that make it read as a well-known name ([] when the slug is refused for
    another reason, or not at all). The literal hyphen-separated words when one alone is the
    problem ("the-firs-lodge" -> "firs"); otherwise the brand's own name ("kuda-bank" -> "kuda")."""
    if not (brands.has_financial_word(slug) or brands.find(slug, lead=True)):
        return []
    parts = [p for p in slug.split("-") if p]
    own = [p for p in parts if brands.has_financial_word(p) or brands.find(p, lead=True)]
    return own or brands.has_financial_word(slug) or brands.find(slug, lead=True)


def brand_message(words: list[str]) -> str:
    return (
        f'This address contains "{words[0]}", which can be confused with a well-known name, so it '
        "cannot be used. Your business name is not affected: choose an address without that word."
    )


def _join_secure(base: str) -> str:
    """ "secure-homes" -> "securehomes": the hyphen is what makes it read as a secure host."""
    return "secure" + base.removeprefix("secure-") if base.startswith("secure-") else base


def _usable_base(base: str) -> str:
    """A base derived from a name, made acceptable so that no business is refused an address over its
    own name: a leading `secure-` loses its hyphen, and a reserved or unusable base gets "-site"."""
    base = _join_secure(base)
    if validate_slug(base) in ("reserved", "invalid_characters"):
        base = _join_secure(f"{base[: MAX_LEN - 5].rstrip('-')}-site")
    return base


def _candidates(base: str):
    yield base
    for n in range(2, 10):
        yield f"{base[: MAX_LEN - 2]}-{n}".rstrip("-")
    for _ in range(5):
        yield f"{base[: MAX_LEN - 5]}-{secrets.token_hex(2)}".rstrip("-")


def suggestions(
    db: Session,
    base: str,
    limit: int = 3,
    tenant_id: UUID | None = None,
    site_id: UUID | None = None,
) -> list[str]:
    """Free, valid alternatives to a taken or reserved slug."""
    base = slugify(base)
    secure_prefixed = base.startswith("secure-")
    if not brand_words(base):  # joined first, "securepaypal" would hide the word to drop
        base = _join_secure(base)
    if validate_slug(base) == "reserved":
        words = brand_words(base)
        # Drop the offending word ("the-firs-lodge" -> "the-lodge"); a system word gets "-site".
        stripped = "-".join(p for p in base.split("-") if p not in words).strip("-")
        if words and len(stripped) >= MIN_LEN:
            base = stripped
        base = _usable_base(base)  # what is left may still be a system word ("secure")
        if secure_prefixed and brand_words(base):  # "secure-kuda" joined reads as the brand
            base = "securesite"
    out: list[str] = []
    for cand in _candidates(base):
        if (
            validate_slug(cand) is None
            and not is_taken(db, cand, tenant_id, site_id)
            and cand not in out
        ):
            out.append(cand)
        if len(out) >= limit:
            break
    return out


def slug_error(reason: str, db: Session | None = None, slug: str = "") -> SiteError:
    messages = {
        "too_short": f"A site address needs at least {MIN_LEN} characters.",
        "too_long": f"A site address can have at most {MAX_LEN} characters.",
        "invalid_characters": "Use lower-case letters, numbers and single hyphens only, "
        "starting and ending with a letter or number.",
        "reserved": "That address is not available.",
    }
    return SiteError(422, "slug_invalid", messages[reason], reason=reason)


def allocate_slug(
    db: Session,
    requested: str | None,
    name: str,
    tenant_id: UUID | None = None,
    fallback_name: str | None = None,
    site_id: UUID | None = None,
) -> str:
    """Pick the slug for a new site.

    An explicit `requested` slug is used as-is or refused (422 invalid, 409 taken with suggestions).
    Without one, a slug is derived from `name` (the business name) and numbered if it is taken; when
    `name` leaves too little to use (all emoji, a script with no Latin letters, "ab"), `fallback_name`
    is tried, and last a random `site-xxxxxx`. The caller inserts the row inside a savepoint and calls
    this again on a unique-index race (see `SiteService.create`).
    """
    if requested is not None:
        slug = requested.strip().lower()
        reason = validate_slug(slug)
        if reason and reason != "reserved":
            raise slug_error(reason, db, slug)
        # A reserved or blocked word answers exactly like an address in use, so create and rename
        # cannot be used to tell the two apart (the probe does the same).
        words = brand_words(slug) if reason == "reserved" else []
        if words:  # a brand word is public policy, so the owner is told which word to change
            raise SiteError(
                409,
                "slug_taken",
                brand_message(words),
                brand_word=words[0],
                suggestions=suggestions(db, slug, tenant_id=tenant_id, site_id=site_id),
            )
        if reason == "reserved" or is_taken(db, slug, tenant_id, site_id):
            raise SiteError(
                409,
                "slug_taken",
                "That address is not available.",
                suggestions=suggestions(db, slug, tenant_id=tenant_id, site_id=site_id),
            )
        return slug

    base = slugify(name)
    if len(base) < MIN_LEN and fallback_name:
        base = slugify(fallback_name)
    if len(base) < MIN_LEN:
        base = f"site-{secrets.token_hex(3)}"
    base = _usable_base(base)
    for cand in _candidates(base):
        if validate_slug(cand) is None and not is_taken(db, cand, tenant_id):
            return cand
    return f"site-{secrets.token_hex(5)}"


SLUG_UNIQUE_INDEX = "ix_sites_slug"


def is_unique_violation(exc: IntegrityError) -> bool:
    """True only for the unique index on `sites.slug`; any other integrity error must surface."""
    orig = getattr(exc, "orig", None)
    name = getattr(getattr(orig, "diag", None), "constraint_name", None)
    if name is not None:
        return name == SLUG_UNIQUE_INDEX
    return "sites.slug" in str(orig).lower()  # SQLite names the column, not the index
