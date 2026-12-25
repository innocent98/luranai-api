"""Site-type playbooks: what a good home page of each kind of site is made of.

The design guide (the cached system prompt) says how to build well in general. A playbook says what
THIS kind of business needs on its pages: the sections of the home page in reading order, the pages
worth adding, the layouts that suit it. The art director (`direction.py`) names the site type; the
playbook text for that type is added to the build's user message, so the system prompt stays one
stable, cacheable block.

A playbook never supplies facts. Every section it asks for must be built from the brief, from parts
that read the owner's data, or from copy that makes no claim about the business (how to enquire, what
the visitor does next); the guide's rules about invented facts still decide what may be written.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# The fewest sections a home page should have. The QA gate and the build check both read this.
MIN_HOME_SECTIONS = 6

GENERAL = "general"


@dataclass(frozen=True)
class Playbook:
    key: str
    label: str
    keywords: tuple[str, ...]
    home: tuple[str, ...]  # the home sections, in reading order: "name: what it holds"
    pages: tuple[str, ...]  # pages worth adding when the facts can fill them
    layout: str  # layout and rhythm ideas for this kind of site


_PLAYBOOKS: tuple[Playbook, ...] = (
    Playbook(
        key="restaurant",
        label="restaurant, cafe, bakery or food business",
        keywords=(
            "restaurant",
            "cafe",
            "café",
            "coffee",
            "bakery",
            "kitchen",
            "catering",
            "food",
            "eatery",
            "pizzeria",
            "grill",
            "bistro",
            "lounge",
            "canteen",
            "bukka",
            "suya",
        ),
        home=(
            "hero: the name, one line on the food, the main action (order, reserve or see the menu)",
            "signature: three to four signature dishes or drinks from the offerings, large and appetising",
            "menu-preview: the menu through <luran-products> (a grid or a list), with a link to the full menu page",
            "story: the kitchen's idea in two short paragraphs beside a picture slot",
            "gallery: a rhythm of picture slots (a mosaic of 4 to 6) of the room and the plates",
            "visit: opening hours (<luran-hours>) and the map (<luran-map>) when the facts have them, else how to order",
            "reviews-or-quote: <luran-reviews> when reviews exist, else a clearly marked sample quote",
            "faq: how to order, reserve, deliver or pay, answered only from the facts",
            "final-cta: one big closing call to action (WhatsApp order, reserve, call to order)",
        ),
        pages=("/menu", "/about", "/contact"),
        layout="Warm, large type and big food pictures. Alternate full-bleed picture bands with calm text bands. A sticky or very visible order action on a phone.",
    ),
    Playbook(
        key="ecommerce",
        label="online shop or retailer",
        keywords=(
            "shop",
            "store",
            "boutique",
            "fashion",
            "clothing",
            "jewellery",
            "jewelry",
            "beauty products",
            "cosmetics",
            "gadgets",
            "electronics",
            "furniture",
            "ecommerce",
            "e-commerce",
            "retail",
            "wholesale",
            "sneakers",
            "bags",
            "perfume",
        ),
        home=(
            "hero: the brand promise, one strong product picture slot, shop-now action",
            "categories: three or four category tiles that link to the shop page (from offering categories)",
            "featured: best-looking products through <luran-products layout=grid limit=8>",
            "why-us: three reasons to buy here, from the facts only (delivery, quality, support), as an icon-free card row",
            "story: who makes or curates the range, beside a picture slot",
            "social-proof: <luran-reviews> when reviews exist, else a clearly marked sample quote",
            "how-to-order: three steps (choose, pay or message, receive), phrased as what the buyer does",
            "faq: orders, delivery, returns and payment, answered only from the facts",
            "final-cta: shop now and the WhatsApp or chat button",
        ),
        pages=("/shop", "/about", "/contact", "/faq"),
        layout="Clean, product-first. Generous white space, a strict grid, large images, small precise type. A cart button (<luran-checkout>) in the header only when the owner takes online payment.",
    ),
    Playbook(
        key="portfolio",
        label="portfolio of a freelancer, creative, photographer or designer",
        keywords=(
            "portfolio",
            "freelance",
            "photographer",
            "photography",
            "designer",
            "illustrator",
            "videographer",
            "filmmaker",
            "artist",
            "architect",
            "developer",
            "creative",
            "stylist",
            "makeup",
            "muralist",
            "writer",
        ),
        home=(
            "hero: the name and a one-line positioning, in very large type, with the contact action",
            "selected-work: four to six project tiles (picture slot, title, one-line description) as an asymmetric grid",
            "services: what they do for clients, three to four short cards",
            "process: four numbered steps of how a project runs (brief, plan, make, hand over), phrased as what the client sees",
            "about: a short personal paragraph beside a portrait slot",
            "testimonial: <luran-reviews> when reviews exist, else a clearly marked sample quote",
            "faq: working with them (how to start, what to send), answered from the facts or the contact methods",
            "contact-cta: a large closing invitation with <luran-form> or the WhatsApp button",
        ),
        pages=("/work", "/about", "/contact"),
        layout="Editorial. Oversized type, asymmetric grids, mixed picture sizes, lots of space. Let the work lead; keep the interface quiet.",
    ),
    Playbook(
        key="agency",
        label="agency, consultancy or professional services firm",
        keywords=(
            "agency",
            "consult",
            "marketing",
            "advertising",
            "lawyer",
            "law firm",
            "legal",
            "accounting",
            "accountant",
            "audit",
            "finance",
            "insurance",
            "real estate",
            "estate agent",
            "construction",
            "engineering",
            "logistics",
            "recruit",
            "software",
            "it services",
            "solutions",
            "firm",
            "clinic",
            "dental",
            "hospital",
            "salon",
            "spa",
            "barber",
            "cleaning",
            "repair",
            "plumb",
            "electric",
            "school",
            "training",
            "tutor",
            "services",
        ),
        home=(
            "hero: what they do and for whom, the main action (get a quote or book a call)",
            "services: three to six services as cards with a one-line benefit each (from offerings)",
            "why-us: three differentiators stated only from the facts, as a split layout with a picture slot",
            "process: four numbered steps from first message to result, phrased as what the client does and gets",
            "work-or-offerings: selected work or the offerings through <luran-products> when the owner has them",
            "social-proof: <luran-reviews> when reviews exist, else a clearly marked sample quote",
            "faq: five questions a new client asks, answered only from the facts or the site's contact methods",
            "contact-cta: a closing band with <luran-form> (a quote or booking form) beside the contact methods",
        ),
        pages=("/services", "/about", "/contact", "/faq"),
        layout="Confident and structured. A clear grid, a restrained palette with one strong accent, alternating split and card layouts. Numbered steps and a closing form carry trust.",
    ),
    Playbook(
        key="organisation",
        label="NGO, church, school, club or community organisation",
        keywords=(
            "ngo",
            "church",
            "ministry",
            "mosque",
            "foundation",
            "charity",
            "nonprofit",
            "non-profit",
            "community",
            "association",
            "cooperative",
            "society",
            "fellowship",
            "parish",
            "outreach",
            "volunteer",
            "club",
            "alumni",
            "youth",
            "orphanage",
        ),
        home=(
            "hero: the mission in one sentence, a warm picture slot, the main action (join, give, visit or contact)",
            "mission: what the organisation exists to do, in two short paragraphs with a pull quote",
            "programmes: three to four programmes, services or ministries as picture cards (from the facts)",
            "get-involved: ways to take part (join, volunteer, attend, donate), each with an action; give or donate only through the owner's own contact method",
            "gatherings-or-news: when and where they meet (<luran-hours> and <luran-map> when the facts have them), else how to find them",
            "stories: <luran-reviews> when reviews exist, else a clearly marked sample quote from a member or beneficiary",
            "faq: visiting, joining or helping, answered only from the facts",
            "final-cta: an invitation to come, join or get in touch (<luran-form> or WhatsApp)",
        ),
        pages=("/about", "/programmes", "/events", "/contact"),
        layout="Human and welcoming. Warm colour, soft large photography, big readable type. Use a quiet full-bleed band for the mission and a clear, kind main action.",
    ),
    Playbook(
        key="event",
        label="event, conference, wedding or launch",
        keywords=(
            "event",
            "conference",
            "summit",
            "wedding",
            "festival",
            "concert",
            "webinar",
            "workshop",
            "launch",
            "expo",
            "meetup",
            "party",
            "tournament",
            "retreat",
            "gala",
            "bootcamp",
        ),
        home=(
            "hero: the event name, date, place and the register or RSVP action; use the facts' exact date and place",
            "about: what the event is and who it is for, beside a picture slot",
            "programme: the schedule or highlights as a timeline; only items the brief states",
            "speakers-or-guests: the people or acts only when the brief names them, else what to expect",
            "venue: the place and how to get there (<luran-map> when the facts have an address)",
            "tickets-or-rsvp: how to register through <luran-form> or <luran-products> when tickets are offerings",
            "faq: dress code, parking, times, refunds, answered only from the facts",
            "final-cta: a big register or RSVP band",
        ),
        pages=("/programme", "/venue", "/register"),
        layout="Bold and dated. Very large type for the name and date, a high-contrast palette, a vertical timeline, a sticky register action on phones.",
    ),
    Playbook(
        key="landing",
        label="landing page for one product, app, offer or service",
        keywords=(
            "landing",
            "mobile app",
            "saas",
            "platform",
            "startup",
            "waitlist",
            "course",
            "ebook",
            "offer",
            "campaign",
            "membership",
            "subscription",
            "newsletter",
        ),
        home=(
            "hero: the promise in one line, a supporting line, the single main action, a picture slot",
            "problem: the problem the visitor has, stated plainly in three short points",
            "solution: how the product or offer solves it, as a feature grid of three to six",
            "how-it-works: three numbered steps from the visitor's side",
            "proof: <luran-reviews> when reviews exist, else a clearly marked sample quote",
            "pricing-or-offer: the offering through <luran-products> when it has prices, else what is included",
            "faq: objections answered only from the facts",
            "final-cta: the main action again, in a full-bleed band",
        ),
        pages=(),
        layout="One long, focused page with the same main action repeated. Strong hero, alternating split sections, a high-contrast closing band. Keep navigation to anchors on the page.",
    ),
    Playbook(
        key=GENERAL,
        label="small business with local customers",
        keywords=(),
        home=(
            "hero: what the business does and for whom, the main action",
            "services-or-offerings: what they offer, as cards or <luran-products> (from the offerings)",
            "why-us: three reasons to choose them, from the facts only, beside a picture slot",
            "how-it-works: three or four numbered steps of how to start, phrased as what the customer does",
            "social-proof: <luran-reviews> when reviews exist, else a clearly marked sample quote",
            "visit-or-contact: opening hours and the map when the facts have them, else the contact methods",
            "faq: questions a new customer asks, answered only from the facts",
            "final-cta: a closing band with the form, WhatsApp or chat button",
        ),
        pages=("/about", "/services", "/contact"),
        layout="Friendly and clear. A restrained palette, one strong accent, alternating split, card and full-bleed band layouts.",
    ),
)

BY_KEY: dict[str, Playbook] = {p.key: p for p in _PLAYBOOKS}
SITE_TYPES: tuple[str, ...] = tuple(BY_KEY)


def playbook(site_type: str | None) -> Playbook:
    return BY_KEY.get(site_type or "", BY_KEY[GENERAL])


def infer_site_type(*texts: str) -> str:
    """A keyword guess at the site type, used when the art director's answer is missing or unusable.
    Earlier playbooks win ties; no match means `general`."""
    haystack = " ".join(t.lower() for t in texts if t)
    best, best_score = GENERAL, 0
    for pb in _PLAYBOOKS:
        score = sum(1 for word in pb.keywords if re.search(rf"\b{re.escape(word)}", haystack))
        if score > best_score:
            best, best_score = pb.key, score
    return best


# What to DRAW (inline SVG, see the guide's "Artwork" section) for each kind of site. The model authors
# this art itself, so no picture is needed for the page to look finished.
ART: dict[str, str] = {
    "restaurant": "draw a bold hero scene or still life in flat shapes (a plate, bowl or cup with steam, leaves, fruit, a table from above), a scalloped or wavy section divider, a repeating food-themed pattern (grains, herbs, tiles) for one band, and a small icon for each dish category or service.",
    "ecommerce": "draw a hero composition of simple product silhouettes on a soft pedestal or colour block (bags, boxes, bottles, tags), category icons, a 'free delivery / secure checkout / easy returns' icon row (only if true), and a geometric pattern behind the closing band.",
    "portfolio": "draw an abstract generative hero composition (overlapping circles, lines, arcs, grids) that expresses the person's craft, a signature mark for the header, project-card cover art in matching colours, and fine line dividers.",
    "agency": "draw a confident abstract hero (layered shapes, gradients, isometric blocks or a network of nodes), one icon per service, a process path (a line with numbered nodes) and a gradient mesh for the closing band.",
    "organisation": "draw a warm hero illustration of community (a row of simple people shapes, hands, a sun or light rays, a leaf, a roof or arch), a heart or hands icon set for programmes, a gentle wave divider, and a quiet pattern behind the donate or join band.",
    "event": "draw a bold poster-like hero (big geometric shapes, stage lights, rays, confetti, a ticket), a date badge, one icon per programme item, and a diagonal or zigzag divider.",
    "landing": "draw a hero product illustration (a stylised screen, card or device made from shapes), one icon per benefit, a simple three-step path, and a gradient band for the closing call to action.",
    "general": "draw a hero illustration that fits the business (simple flat shapes in the palette), one icon per service or value, a wave or curve divider between contrasting sections, and a pattern behind the closing band.",
}


# The motion that suits each kind of site (the guide's "Motion" section has the patterns and the rules).
MOTION: dict[str, str] = {
    "restaurant": "a hero entrance, staggered reveal of the dishes, a slowly drifting warm gradient behind the hero, a gentle float on drawn garnishes, hover lift on menu cards.",
    "ecommerce": "staggered reveal of product cards, hover lift and press on buttons, a marquee of delivery or payment promises (only true ones), a count-up for real figures.",
    "portfolio": "a bold hero entrance, parallax-lite on the lead image or shape, staggered reveal of project cards, a self-drawing line under the name, a header that blurs after scrolling.",
    "agency": "an animated gradient mesh behind the hero, a self-drawing process line, staggered reveals, a client-name marquee (only real clients), count-ups for real results.",
    "organisation": "slow, warm reveals, floating drawn shapes in the hero, a count-up for real impact figures, a calm drifting gradient behind the donate or join band.",
    "event": "a dramatic hero entrance, a marquee of programme highlights, staggered reveal of the schedule, drifting light shapes behind the hero.",
    "landing": "a hero entrance, one drifting gradient mesh, staggered benefit cards, a self-drawing step path, hover and press states on the main button.",
    "general": "a hero entrance, staggered reveals of cards and headings, one slow drifting gradient or floating drawn shape, hover and press states, a blurring header.",
}


def playbook_text(site_type: str | None) -> str:
    """The playbook as it is added to the build's user message."""
    pb = playbook(site_type)
    home = "\n".join(f"{i}. {line}" for i, line in enumerate(pb.home, 1))
    lines = [
        f"Site type: {pb.key} ({pb.label}). Build it as a {pb.key} site; this is what such a site needs.",
        f"Home page: at least {MIN_HOME_SECTIONS} sections besides the header and footer, in this order (merge or add sections as the facts allow, but keep this arc):",
        home,
    ]
    if pb.pages:
        lines.append(
            "Pages worth adding when the facts can fill them: " + ", ".join(pb.pages) + "."
        )
    lines.append(f"Layout: {pb.layout}")
    lines.append("Artwork: " + ART.get(pb.key, ART[GENERAL]))
    lines.append(
        "Motion (patterns and rules in the guide; calmer for a serious business): "
        + MOTION.get(pb.key, MOTION[GENERAL])
    )
    return "\n".join(lines)
