# Offerings catalog: FE integration guide, part 2 (chat, quote, lead, alerts)

**Status:** AI path (stream S2) built and exercised on 2026-10-31 on branch `feature/offerings-ai-grounding` (draft PR #197, stacked on S1's #195). Part 1 (`docs/fe-integration-guide-offerings.md`) covers the REST API the dashboard builds against; this part covers what the **chat** returns and what the **lead** and **notifications** now carry.

**Every body below is copied from a capture of the running app** (API + arq worker + Postgres 15 + Redis + the fake WhatsApp sidecar), stored in `docs/fe-integration-captures/offerings-ai/`; the file number is cited under each block. Re-derive any claim with `scripts/capture_offerings_ai.py` (instructions in its header). Ids and timestamps come from a throwaway database; tokens are `<jwt-placeholder>`; tenants and data are fake.

**What was NOT real in the live run (read this before trusting the wording of any reply):** the language model was a **deterministic stand-in** (`tests/fakes/live_stub_offerings.py`, built on `scripts/offerings_eval.py`). It reads the catalog block the real code injected and answers from it, and it types a literal price on cue ("exact price" questions) so the guard shows up. So the **shape** of every response, the guard, the cart, the quote, the lead and the alerts are real; the **wording** of replies is not what a real model says. Cloudinary and image moderation were stand-ins (photo URLs are made up). Voice, strict (fail-closed) mode and the WhatsApp photo/quote-text messages were not run live (see section 11). `token_breakdown` numbers in these captures come from the stand-in and are meaningless (a negative `completion_tokens` is a stand-in artefact); ignore them.

> **CHANGE (branch `fix/offerings-strip-ref-from-customer-text`, after these captures; SOP `docs/sop/offerings_strip_ref_from_customer_text.md`): the `#N` item number no longer appears in the reply text.** Every reply body, WhatsApp `text` and WhatsApp photo caption quoted in this guide was captured BEFORE this change and still shows `#1 Canvas sneaker black - ...`; today the same line reads `Canvas sneaker black - ...` and the caption reads `Canvas sneaker · ₦12,000 · In stock`. `meta.offerings.items[].ref` (`"#12"`), the cards and `meta.offerings` are unchanged. The stored `message.content` is the cleaned text (what the customer read). **Not re-captured live**: this note comes from the unit and end-to-end tests of that branch, not from a capture; re-capture before relying on exact wording.

## 1. What the feature is, in the FE's terms

When a tenant has at least one **active** item and has not switched the catalog off, the AI answers "what do you have / how much / is it in stock" from the catalog, read live from the database, on every channel (web widget, hosted page, WhatsApp, voice). The chat response then carries **cards** to render (`meta.offerings`). When a customer chooses items, the backend (not the model) writes a **lead with wanted items**, may attach a **quote card** (`meta.quote`), and alerts the owner. Prices are never trusted from the model: a code guard checks every reply and replaces a reply that states a price that is not in the catalog.

**Nothing changes for a tenant with no active items**: the chat response has **no `offerings` key at all**, the prompt is byte-identical to before, and the **reply is never read, scanned or modified** (a test monkeypatches every catalog function to raise; a 60-reply corpus comes back byte-identical). Treat "key absent" and "key present" as two different states (section 3).

There is **no new endpoint** in this part. What changes:

| Where | What is new |
|---|---|
| `POST /api/v1/chat/message` (and the customer-token and voice routes that share it) | `message.meta.offerings`; `message.meta.quote` can now come from the catalog |
| `GET /api/v1/leads/{id}` | `data.interests[]` filled by the AI path (shape defined in part 1); `source` follows the channel; two new score rows |
| `GET /api/v1/notifications` | new event `offering_request` |
| `GET /api/v1/offerings/misses` (part 1) | now written by the AI path |

## 2. When the AI does what (what the FE will see)

| Customer says | Reply | `meta.offerings.mode` | Cards | Extra |
|---|---|---|---|---|
| "What do you have?" | the menu (up to 12 items) | `browse` | up to 5, those the reply names | |
| Names an item / asks a price | the item at its live price | `detail` | the items the reply is about | |
| Asks for something not listed | "not in our catalog", asks whether to connect the team (a whole-message yes ("yes", "ok", "yes please", "yes o", "connect me") next starts the handover; any other message is answered normally. **Captured live** (in-process test client against the real app, `docs/fe-integration-captures/offerings-handover/`): the yes returns `should_escalate: true`, `escalation_reason: "Not in the catalog: the customer was offered the team"`, a `ticket_id`, and `message.content` "Perfect! Connecting you with someone from our team now.\n\nSomeone from our support team will be with you shortly." with `message.meta: {"escalation_confirmed": true}`. For a tenant that requires a name before a handover the same yes returns `should_escalate: false`, `ticket_id: null`, `message.content` "Before I connect you with a support agent, what name should I share with the team?" and `message.meta: {"contact_capture_required": true, "contact_capture_fields": ["name"]}`: render it as a normal assistant message and keep the input open; the handover completes after the customer answers. Do not show `escalation_reason` to customers; it is staff-facing) | `none` | none | the term is counted in Not-found |
| Asks for a sold-out item | says it is sold out | `detail` | the item (`availability: "out_of_stock"`) | never offered as available |
| Haggles on a listed price | code-written: `The listed price for … is ₦… and it is firm.` | `detail` | | `guard.checked` false (no model text) |
| Offers a price on a **negotiable** item | code-written: `I've noted your offer of ₦…` + handover line | `detail` | | offer stored on the lead; `auto_escalate`; **no quote** |
| Chooses items (sales agent on) | confirms them back | `detail` | | lead + `interests` + owner alert (+ quote when allowed) |

## 3. `meta.offerings`

Present on an assistant message **only when the tenant had a catalog block injected for that turn**. Shape (frozen cross-stream contract):

| Field | Type | Notes |
|---|---|---|
| `mode` | `"browse"` \| `"detail"` \| `"none"` | `none` also covers "the lookup failed and the reply was price-free" (not run live) |
| `items[]` | array, **0 to 5** | the items **the reply is about**, from rows read this turn |
| `items[].ref` | string | `"#12"`, the per-business item number the owner sees |
| `items[].offering_id` | uuid | |
| `items[].name` | string | |
| `items[].price_text` | string | **already formatted**: `"₦12,000"`, `"from ₦5,000 per phone"`, `"price on request"`. Do not format or parse it |
| `items[].availability` | `"in_stock"` \| `"limited"` \| `"out_of_stock"` \| `"on_request"` | |
| `items[].cover_image_id` | uuid or `null` | |
| `items[].cover_url` | string or `null` | the **400 px card rendition** of the cover (not the stored original) |
| `items[].photo_count` | integer | 0 when none |
| `shown_at` | ISO 8601 with offset | when the catalog was read. **Cards are a snapshot:** show "as of <time>" when older than 1 hour |
| `guard` | object | `{checked, blocked, regenerated, fell_back}`, all booleans; for the pilot audit, not for display |

Browse (capture `01`, `meta` shown without the unchanged retrieval and token fields):

```json
{
  "escalation_action": "no_escalation",
  "offerings": {
    "mode": "browse",
    "items": [
      {
        "ref": "#1",
        "offering_id": "da917319-c987-4bb1-86f4-51efe9df7981",
        "name": "Canvas sneaker black",
        "price_text": "₦12,000",
        "availability": "in_stock",
        "cover_image_id": "b59a94aa-52d0-48a1-a872-1763aa18929f",
        "cover_url": "https://res.cloudinary.com/demo/image/upload/c_limit,w_400,q_auto,f_jpg/v1730000000/luran/offerings/2c69e301-ee2d-4ab0-af75-3694e0c34a8c/251d6f3e67014f8d91248894cc930743.jpg",
        "photo_count": 2
      },
      {
        "ref": "#2",
        "offering_id": "31dcf8e1-49d3-4fd3-a73c-e6a03502ae80",
        "name": "Canvas sneaker white",
        "price_text": "₦13,500",
        "availability": "in_stock",
        "cover_image_id": null,
        "cover_url": null,
        "photo_count": 0
      },
      {
        "ref": "#3",
        "offering_id": "f657e106-a129-42ad-b248-ab33a537bc97",
        "name": "Leather bag",
        "price_text": "₦45,000",
        "availability": "in_stock",
        "cover_image_id": null,
        "cover_url": null,
        "photo_count": 0
      },
      {
        "ref": "#4",
        "offering_id": "7b03dba9-d1ff-4a08-8cfc-cd6f1e1051ae",
        "name": "Phone repair",
        "price_text": "from ₦5,000 per phone",
        "availability": "in_stock",
        "cover_image_id": null,
        "cover_url": null,
        "photo_count": 0
      },
      {
        "ref": "#5",
        "offering_id": "ebad2fac-fb55-4537-b697-fb7f7364532a",
        "name": "Beach sandals",
        "price_text": "₦8,000",
        "availability": "out_of_stock",
        "cover_image_id": null,
        "cover_url": null,
        "photo_count": 0
      }
    ],
    "shown_at": "2026-10-31T11:24:21.338264+00:00",
    "guard": {
      "checked": true,
      "blocked": false,
      "regenerated": false,
      "fell_back": false
    }
  }
}
```

A single item with two photos (capture `02`; the reply text is `"The Canvas sneaker black is ₦12,000, in stock."`):

```json
{
  "mode": "detail",
  "items": [
    {
      "ref": "#1",
      "offering_id": "da917319-c987-4bb1-86f4-51efe9df7981",
      "name": "Canvas sneaker black",
      "price_text": "₦12,000",
      "availability": "in_stock",
      "cover_image_id": "b59a94aa-52d0-48a1-a872-1763aa18929f",
      "cover_url": "https://res.cloudinary.com/demo/image/upload/c_limit,w_400,q_auto,f_jpg/v1730000000/luran/offerings/2c69e301-ee2d-4ab0-af75-3694e0c34a8c/251d6f3e67014f8d91248894cc930743.jpg",
      "photo_count": 2
    }
  ],
  "shown_at": "2026-10-31T11:24:21.729972+00:00",
  "guard": {
    "checked": true,
    "blocked": false,
    "regenerated": false,
    "fell_back": false
  }
}
```

Not listed (capture `04`; reply `"I don't have that listed. Would you like me to connect you with the team?"`): note `mode: "none"` and **no cards**.

```json
{
  "mode": "none",
  "items": [],
  "shown_at": "2026-10-31T11:24:21.883130+00:00",
  "guard": {
    "checked": true,
    "blocked": false,
    "regenerated": false,
    "fell_back": false
  }
}
```

### Field-nesting traps

- **Cards are not the cart.** `items[]` lists what the *reply* is about, not what the customer has chosen. In capture `11` the customer already had two black sneakers and added a white one: the card list holds only the white sneaker while `meta.quote` holds both lines. Never derive the cart from the cards.
- **`meta.offerings` absent vs present.** A tenant with no active items (or the catalog switched off) has no `offerings` key. A tenant with items has it on **every** assistant reply, including replies with `items: []`.
- `cover_url` and `cover_image_id` are `null` (present, not absent) when the item has no photo.
- `meta.quote` in a **chat response** has `{currency, line_items, total}` plus the card fields the quote-email feature (#200/#202) adds on every quote, plan-tier or catalog: `emailed` (bool), `email_offer` (bool) and, once sent, `emailed_to` (the masked address, never the full one); no `id`, no `status`. A catalog quote is emailed to the visitor through the same path, once, with the masked-only wording written by code. See `docs/fe-integration-guide-sales-quote-email*.md` for those fields. The same quote read from the lead detail endpoint has `id`, `status` and `created_at`.
- The lead detail keeps its own envelope `{ "success": true, "data": ... }`; the chat response is un-enveloped.

## 4. Prices are written by code, not by the model (what the customer sees)

**The model never types an amount.** In the catalog block the model sees each item's price as an internal token (`[[price:#2]]`) and writes that token; **after** the safety check, code replaces each token with the item's live `price_text` from the database. The customer (and the FE) only ever see the resolved text, for example `₦13,500`. **Tokens are internal: they never appear in a response, in `meta`, in a stored message, on WhatsApp or in voice.** If you ever see `[[price:` in a reply, that is a bug: report it.

The same safety net also stops **promises with no figure** ("I'll make it cheaper for you", "I go reduce am", "Okay, I accept that"): such a reply is regenerated once and then replaced by the code reply, exactly like a typed price; nothing changes in the response shape.

If the model types a literal amount anyway (or a token for the wrong item, or an unknown one), the reply is rejected by code, the model is asked **once more**, and if that also fails the customer gets a reply **built from the database rows**. Nothing changes in the response shape for any of this; the FE needs to know three things:

1. A guarded turn takes longer (a second model call). Show your normal typing indicator; do not time out early.
2. `meta.offerings` is **unchanged** by the token design: same fields as section 3, and `items[].price_text` is the already-formatted price. `guard` is `{checked, blocked, regenerated, fell_back}`; `checked` is `false` on a turn answered entirely by code (bargaining, below).
3. A fallback reply is a plain list of the matched items followed by an offer of the team, and `message.meta.escalation_action` is `"offer_escalation"` (it is on the message's `meta`, not at the top of the response). Treat it exactly like the existing "would you like to talk to someone" consent step (the customer answers yes/no in the next message; nothing else to build).

The stand-in typed a literal price first, the guard rejected it, the regenerated reply used the token, and the customer saw only the live price (capture `25`; customer: "what is the exact price of the white sneaker?"; final reply `"The Canvas sneaker white is ₦13,500, in stock."`):

```json
{
  "checked": true,
  "blocked": true,
  "regenerated": true,
  "fell_back": false
}
```

Both attempts typed a price, so the reply was built from the rows (capture `26`; customer: "what is the final exact price of the black sneaker?"). The reply text is:

```text
Here is what we have listed:
#1 Canvas sneaker black - ₦12,000 - in stock
#2 Canvas sneaker white - ₦13,500 - in stock
Would you like me to connect you with the team?
```

and the response carries:

```json
{
  "escalation_action": "offer_escalation",
  "offerings": {
    "mode": "detail",
    "items": [
      {
        "ref": "#1",
        "offering_id": "da917319-c987-4bb1-86f4-51efe9df7981",
        "name": "Canvas sneaker black",
        "price_text": "₦12,000",
        "availability": "in_stock",
        "cover_image_id": "b59a94aa-52d0-48a1-a872-1763aa18929f",
        "cover_url": "https://res.cloudinary.com/demo/image/upload/c_limit,w_400,q_auto,f_jpg/v1730000000/luran/offerings/2c69e301-ee2d-4ab0-af75-3694e0c34a8c/251d6f3e67014f8d91248894cc930743.jpg",
        "photo_count": 2
      },
      {
        "ref": "#2",
        "offering_id": "31dcf8e1-49d3-4fd3-a73c-e6a03502ae80",
        "name": "Canvas sneaker white",
        "price_text": "₦13,500",
        "availability": "in_stock",
        "cover_image_id": null,
        "cover_url": null,
        "photo_count": 0
      }
    ],
    "shown_at": "2026-10-31T11:24:28.775469+00:00",
    "guard": {
      "checked": true,
      "blocked": true,
      "regenerated": true,
      "fell_back": true
    }
  }
}
```

## 5. Price offers and haggling (the AI never agrees to a lower price)

**Bargaining turns are answered by code, not by the model.** When the customer's latest message contains a money figure below a price in play (written any way: `₦9,000`, `9k`, a bare `abeg 9000`, `nine thousand`), an explicit bargaining phrase ("last price", "discount", "reduce am", "e too cost", "the price is too high", a Yoruba, Hausa or Igbo phrase for it), or the model reports an offer, the model's text is dropped and the reply is built from fixed sentences. The reply is one of:

- **firm price** (fixed-price item, first offer): `The listed price for the Canvas sneaker black is ₦12,000 and it is firm.` Captures `06` ("Can you do ₦10,000 for the black sneaker?") and `07` ("my final offer is ₦9,000 for the white sneaker"); `guard.checked` is `false` because no model text was involved. No human is pulled in and no offer is stored as pending.
- **open to offers / noted**: for a **negotiable** item below the list price, `I've noted your offer of ₦30,000 for the Leather bag.` plus `I'm handing this to the team now; they'll take it from here.` Capture `08` ("I'll pay 30k for the leather bag"):

```json
"I've noted your offer of ₦30,000 for the Leather bag.\n\nI'm handing this to the team now; they'll take it from here."
```

- The conversation is handed over **now**: `should_escalate` is `true`, `ticket_id` is set and `message.meta.escalation_action` is `auto_escalate`. **On a voice call** the customer is asked first and never handed over silently: the reply says `Would you like me to connect you with the team?` (not "I'm handing this to the team now") and `escalation_action` is `offer_escalation` (unit-tested, not run live). From then on the existing escalated-conversation behaviour applies (covered by `tests/api/v1/test_chat_escalated_suppression.py`; a later customer message was not sent in the live run).

```json
"Customer made a price offer"
```

```json
true
```

A message with a figure and **no item named** ("I fit pay 18k", "Pls sell for 18,000") is also an offer when the conversation already has items in play (shown or wanted earlier); with none in play it is an offer candidate for a human: the reply is `I can't change prices myself, but the team can discuss it with you.` followed by `Would you like me to connect you with the team?` (a consent step, `escalation_action` `offer_escalation`, capture `29` below). Payment arrangements ("12,500 now and the balance on delivery"), years and model numbers ("a 2016 Camry", "MacBook Air M2 2022"), numbers inside an item's name and counts before an item noun ("50 sausage rolls") are not offers. An offer stays "pending" (no quote is made) until a human has joined the conversation after it; a quote is made again on the next cart once a human has taken it up.

Two tiers keep ordinary questions out of this path: a **strong** signal (above) gets the code-only reply; wording that is only a bargain beside a figure ("can you do", "how about", "make it") and numbers next to units or identifiers (`size 44`, `order number is 10021`, `150 guests`, a phone number) are **not** offers, so "can you do delivery to Lekki?" is answered by the model as usual (capture `28`; the guard still checks it). A bare figure below the price in capture `27` ("black sneaker abeg 9000") gets the firm-price line:

```json
"The listed price for the Canvas sneaker black is ₦12,000 and it is firm."
```

Capture `28` (ordinary question that only looks like bargaining; `guard.checked` is `true`, the model answered):

```json
"I've noted your request; the team will confirm."
```

A figure with no item named and nothing in the conversation to compare it with (capture `29`, "I fit pay 18k"): `guard.checked` is `false`, no model text, `message.meta.escalation_action` is `offer_escalation`:

```json
"I can't change prices myself, but the team can discuss it with you.\n\nWould you like me to connect you with the team?"
```

A bargaining turn keeps the agreement rules armed for the next few replies (a countdown stored on the session, five replies; a plain "yes/okay" is only judged in sentences about an item, a price or an offer), so "so you agree?" followed by "Yes, deal." cannot slip through. Nothing for the FE to render.

A figure **at or above** the list price is not an offer: it is ignored and the normal reply stands. A figure on a fixed-price item is stored on the lead, but the listed price stands and no human is forced; if the customer insists on the same item again, the conversation is handed over like above. **No quote is made while an offer on a negotiable or unpriced item is pending, on this turn or any later one** (a human prices it): a later turn with the same cart gets no quote card and the reply ends with `A team member will confirm the price.` The figure must be one the customer wrote in their **current** message; an offer the model invents, a sold-out item, or an amount above ₦10,000,000,000 is ignored.

The stored offer, as the owner sees it on the lead (capture `09`, `data.interests`):

```json
[
  {
    "ref": "#3",
    "name": "Leather bag",
    "price_mode": "fixed",
    "price": 45000,
    "price_note": null,
    "qty": 1,
    "offered_price": 30000
  }
]
```

An offer made **after** the first cart (capture `23`) is recorded, hands over, makes no new quote, and raises its own owner alert titled `Price offer` (capture `24`, newest first), because the once-per-lead cart alert would otherwise swallow it:

```json
"I've noted your offer of ₦30,000 for the Leather bag.\n\nI'm handing this to the team now; they'll take it from here.\n\nA team member will confirm the price."
```

```json
{
  "id": "18c87408-6513-4485-ab17-a468a85554c1",
  "event": "offering_request",
  "title": "Price offer",
  "body": "A customer offered ₦30,000 for Leather bag (listed ₦45,000). 3 × Leather bag (listed ₦45,000), customer offered ₦30,000",
  "read_at": null,
  "created_at": "2026-10-31T11:24:28.508855+00:00"
}
```

## 6. Wanted items, the quote card and the owner alert

When the Sales Agent is on and a customer chooses items, the backend writes the lead's wanted items and alerts the owner once. The quote card appears only when **all** of these hold: the plan includes quotes (`sales_close`), the tenant has quotes switched on, every chosen item has a **fixed** price, no price offer is pending on the lead, every line of the cart could be resolved, and the total fits the quote column (about ₦2.1 billion). A cart over that limit makes no quote, and code adds `This order is too large for me to total; a team member will confirm the price.` and hands the conversation over. A `from` or `on request` item gives wanted items and the alert but **no quote card** (a person prices it).

First cart (capture `10`, "I want 2 black sneakers"):

```json
{
  "currency": "NGN",
  "line_items": [
    {
      "label": "Canvas sneaker black",
      "detail": "2 × ₦12,000",
      "amount": 24000
    }
  ],
  "total": 24000,
  "emailed": false,
  "email_offer": true
}
```

The cart changed to include a white sneaker, so a **new** quote is made (capture `11`, `meta.quote`):

```json
{
  "currency": "NGN",
  "line_items": [
    {
      "label": "Canvas sneaker black",
      "detail": "2 × ₦12,000",
      "amount": 24000
    },
    {
      "label": "Canvas sneaker white",
      "detail": "1 × ₦13,500",
      "amount": 13500
    }
  ],
  "total": 37500,
  "emailed": false,
  "email_offer": true
}
```

The customer confirms without changing anything (capture `12`): **no `quote` key** in `meta`, and no new quote or alert. Render the card you already have; do not expect one on every turn.

A `from`-priced line (capture `13`, "I'll take the phone repair"): wanted items are recorded, **no `quote`** in `meta`:

```json
{
  "escalation_action": "no_escalation",
  "offerings": {
    "mode": "detail",
    "items": [
      {
        "ref": "#4",
        "offering_id": "7b03dba9-d1ff-4a08-8cfc-cd6f1e1051ae",
        "name": "Phone repair",
        "price_text": "from ₦5,000 per phone",
        "availability": "in_stock",
        "cover_image_id": null,
        "cover_url": null,
        "photo_count": 0
      }
    ],
    "shown_at": "2026-10-31T11:24:22.916827+00:00",
    "guard": {
      "checked": true,
      "blocked": false,
      "regenerated": false,
      "fell_back": false
    }
  }
}
```

**A cart line that cannot be found never disappears silently.** Items must have been shown or chosen earlier in this conversation (or be in this turn's list) and still be active. When a line cannot be resolved (unknown, removed, or sold out), the earlier wanted items are kept, no quote is made, and code adds a sentence such as `I couldn't add Beach sandals: it is sold out.` or `I couldn't add #99: it isn't something I can find in this chat's list.`

**Totals are computed by code** as the sum of quantity times the price read from the database after the reply; the model never states a total. The detail text of each line is `"<qty> × <price>"` (a price note such as `per cut` is appended when the item has one).

## 7. The lead

`GET /api/v1/leads/{id}` after the first cart (capture `14`, `data`; long fields trimmed to the ones this feature touches):

```json
[
  {
    "ref": "#1",
    "name": "Canvas sneaker black",
    "price_mode": "fixed",
    "price": 12000,
    "price_note": null,
    "qty": 2,
    "offered_price": null
  },
  {
    "ref": "#2",
    "name": "Canvas sneaker white",
    "price_mode": "fixed",
    "price": 13500,
    "price_note": null,
    "qty": 1,
    "offered_price": null
  }
]
```

- `interests[]` is the latest non-empty cart. A later cart **replaces** the selection (an item the customer drops disappears, an earlier offer on a kept item carries over). An empty cart never clears it.
- Snapshots: name, price mode, price and note are what the customer was shown, copied at that time; a later edit or delete of the item never rewrites them.
- **Score rows:** two rows exist only when fired and are **not** in the usual nine: `selected_items` ("Chose items from the catalog", weight 15) and `price_offer` ("Made a price offer", weight 5). Do not assume `score_breakdown` always has nine rows. Capture `14` shows the fired row:

```json
{
  "key": "selected_items",
  "label": "Chose items from the catalog",
  "weight": 15,
  "fired": true
}
```

- **Lead source follows the channel.** Web widget `chat_widget`, hosted page `hosted_page`, WhatsApp `whatsapp`, voice `voice` (it used to be always `chat_widget`). The field is `data.source.landing_page` (and `source_label`). Capture `14` (web): `chat_widget`; capture `22` (WhatsApp): `whatsapp`.

```json
{
  "landing_page": "whatsapp",
  "utm": null,
  "channel": null,
  "first_seen": "2026-10-31T11:24:24.593182+00:00"
}
```

## 8. Notifications

The first committed cart of a conversation raises the new event `offering_request`; a quote raises `quote_generated` as before. Capture `15` (`GET /api/v1/notifications`, the two newest items):

```json
{
  "id": "801f5fe6-1881-4850-9f96-63f6f215edb5",
  "event": "offering_request",
  "title": "New item request",
  "body": "A customer · 1 × Phone repair (listed ₦5,000)",
  "read_at": null,
  "created_at": "2026-10-31T11:24:22.964262+00:00"
}
```

```json
{
  "id": "cbd23eb1-af3c-47fa-83cf-a8017c97905b",
  "event": "quote_generated",
  "title": "New quote",
  "body": "₦37,500 · a prospect",
  "read_at": null,
  "created_at": "2026-10-31T11:24:22.726000+00:00"
}
```

In-app and Slack bodies carry the items with their listed prices and any figure the customer offered, in the tenant's currency (`A customer · 2 × Canvas sneaker black (listed ₦12,000)`). Slack text is escaped (`<!channel>` and links in a customer's name cannot fire). The CRM payload gets an `interests` list (`ref, name, qty, price, offered_price`). The conversation link of spec 8.5 is the existing dashboard link; a per-conversation deep link was not built (route unknown).

The e-mail (when the tenant's alert e-mail is on) lists the wanted items with the listed price and any figure the customer offered; Slack and CRM follow the same plan gate as quote alerts. The in-app text names the customer only when the lead already has a name (here the stand-in captured none, hence "A customer").

## 9. Support-mode tenants (Sales Agent off)

They get the same grounded answers and cards, but **no lead, no wanted items, no recorded offer and no alert**. Capture `16` has `meta.offerings`; capture `17` counts the leads in the database:

```json
0
```

The dashboard should tell such a tenant "Turn on the Sales Agent to capture wanted items and offers".

## 10. WhatsApp

Same pipeline, same `meta.offerings` on the stored assistant message. What the customer's phone receives is only the reply **text**; the cards and the quote card never reach WhatsApp. The reply is plain text with no markdown. What the fake sidecar received for "What do you have?" and "I want 2 black sneakers" (capture `20`):

```json
[
  {
    "key": "<session-key-placeholder>",
    "to_ref": "198765432111@lid",
    "text": "Here is what we have:\n#1 Canvas sneaker black - ₦12,000\n#2 Canvas sneaker white - ₦13,500\n#3 Leather bag - ₦45,000\n#4 Phone repair - from ₦5,000 per phone\n#5 Beach sandals - ₦8,000"
  },
  {
    "key": "<session-key-placeholder>",
    "to_ref": "198765432111@lid",
    "text": "Noted: 2 × Canvas sneaker black. What name should I put down?"
  }
]
```

The conversation as an agent sees it (capture `21`, last assistant message): `meta.channel` is `"whatsapp"` and the message carries `meta.offerings` and `meta.quote`:

```json
{
  "escalation_action": "no_escalation",
  "offerings": {
    "mode": "detail",
    "items": [
      {
        "ref": "#1",
        "offering_id": "da917319-c987-4bb1-86f4-51efe9df7981",
        "name": "Canvas sneaker black",
        "price_text": "₦12,000",
        "availability": "in_stock",
        "cover_image_id": "b59a94aa-52d0-48a1-a872-1763aa18929f",
        "cover_url": "https://res.cloudinary.com/demo/image/upload/c_limit,w_400,q_auto,f_jpg/v1730000000/luran/offerings/2c69e301-ee2d-4ab0-af75-3694e0c34a8c/251d6f3e67014f8d91248894cc930743.jpg",
        "photo_count": 2
      }
    ],
    "shown_at": "2026-10-31T11:24:26.027338+00:00",
    "guard": {
      "checked": true,
      "blocked": false,
      "regenerated": false,
      "fell_back": false
    }
  },
  "quote": {
    "currency": "NGN",
    "line_items": [
      {
        "label": "Canvas sneaker black",
        "detail": "2 × ₦12,000",
        "amount": 24000
      }
    ],
    "total": 24000,
    "emailed": false,
    "email_offer": false
  },
  "channel": "whatsapp"
}
```

Catalog **photos** and the **quote as a second text message** on WhatsApp belong to another stream (S4b) and are **not** in this branch: until it lands, a WhatsApp customer sees the text only.

## 11. Verification table

| Behaviour | Verified |
|---|---|
| Shape of `meta.offerings` (browse, detail with photos, none) | **Live** (captures 01, 02, 04), model stand-in |
| `cover_url` is the 400 px rendition | **Live** (capture 02; a first run showed the stored original, fixed and re-captured) |
| `#N` item numbers removed from the reply text, stored content and WhatsApp photo caption; cards keep `ref` | Unit + end-to-end tests and the stand-in eval only (**not a live capture**); real-model behaviour not verified until the owner's gate run |
| Token resolution: the customer sees live `price_text`, no token in any response | **Live** (every capture with a price; 25) with the stand-in. The real model's habit of writing tokens: **not verified** (staging eval) |
| Guard regeneration and code fallback, `guard` flags, `message.meta.escalation_action: offer_escalation` | **Live** with a stand-in that types a literal price on cue (25, 26). Behaviour against the real model: **not verified** (the eval gate on staging does that) |
| Lead `source` follows the channel (whatsapp, voice, hosted_page) **only for tenants with catalog items**; every other sales tenant keeps `chat_widget` as before | Unit test (`test_a_tenant_without_a_catalog_keeps_todays_lead_source_on_whatsapp`) |
| Bargaining turns answered by code (firm price / noted offer + handover), `guard.checked` false | **Live** (06, 07, 08, 23, 27, 29); ordinary question not intercepted (28). Detection rates (the reviewer's sets: haggling 40/40, ordinary 0/40, also with nothing matched; earlier sets 49/49 and 0/28) are unit tests |
| Offer at or above the list price ignored; unknown/foreign token rejected; token resolved on WhatsApp and voice paths; false-block rates (n40 fashion set 0 unexpected blocks, 40-reply clinic/law set 0) | Unit tests only (`tests/offerings_ai/`) |
| Offer on a negotiable item stored, conversation handed over (`auto_escalate`, ticket), no quote | **Live** (08, 09). On voice the handover is a consent step (`offer_escalation`): unit test only |
| Offer after the cart: separate `Price offer` alert, no new quote | **Live** (23, 24) |
| Overflow past the quote column, rollback of every non-fatal step, dropped/unresolved lines, pending-offer quote block, lead row lock | Unit and endpoint tests; the lock was checked against real Postgres (`tests/offerings_ai/test_lead_lock.py`). Not run live |
| Two parallel turns on one lead | Row lock proven on Postgres; a true concurrent chat run was **not** done |
| Cart to lead, `interests`, quote totals, no second quote when unchanged, new quote when changed | **Live** (10, 11, 12, 14) |
| `from` line gives no quote | **Live** (13) |
| Lite plan or quotes-off gives wanted items and no quote | Unit tests only (no second plan tenant in the live run) |
| Notification event and text | **Live** (15); e-mail body: unit test only (no SMTP in the live run) |
| Tenant with no active items: no `offerings` key and a byte-identical prompt | Unit tests only (a pinned golden prompt); every tenant in the live run had items |
| Support-mode tenant records nothing | **Live** (16, 17) |
| WhatsApp text path, `source: whatsapp`, plain text | **Live** with the fake sidecar (20, 21, 22). The real sidecar: **not verified** |
| WhatsApp photos and quote text message | **Not built here** (S4b) |
| Voice | **Not run** (same `send_message`, same guard; TTS reading of `₦` untested) |
| Fail-closed mode (lookup failed): no price in the reply | Unit and endpoint tests only; cannot be triggered live without fault injection |
| Stale-list caveat ("as of the owner's last update") | Unit tests on the block text only |
| Hosted-page `source` value | Unit test only (needs a visitor created from the support page) |
| Wording quality, availability wording, tone | **Not verified**: only the real model on staging can show it (`scripts/offerings_eval.py --model real`) |

## 12. UX consequences the FE must surface

- **The item number (`#12`) is internal.** It is never in a reply, in the stored text or in a WhatsApp caption. Show `items[].ref` only where the owner sees item numbers (the dashboard), not to the customer.
- **Cards are snapshots.** Show "as of <time>" when `shown_at` is older than an hour; never refresh a price client-side.
- **Prices in a reply are always the live database price, written by code.** Never try to parse a price out of reply text or expect a token in it; use `meta.offerings.items[].price_text` for cards.
- **A reply can come from the database, not the model** (guard fallback). Show it like any reply; the offer of the team that ends it is real and the next "yes" opens the existing consent flow.
- **The AI will not discount.** If a customer asks for a lower price the answer is a fixed code-written sentence with the listed price; for negotiable items the owner is told and the conversation is handed over. Do not add your own "make an offer" UI.
- **No quote is not an error.** Quote cards are conditional (section 6); the wanted items are still on the lead.
- **Do not show `guard` or `mode` to customers.** They exist for the audit.
