# FE integration guide: product options and stock

For the **dashboard** (options editor, order badge) and the **site renderer** (product cards, cart,
checkout). Bodies below are copied from `docs/fe-integration-captures/site-product-options/` (file number in
brackets), taken from the real app on Postgres. **Faked:** Paystack is a mock, and the item photo is an
inserted row with an example address. Objects are trimmed to the fields that matter here; nothing is renamed.

## What it is

An item can have one or two options ("Size", "Colour"). Each combination has its own price, stock count and
photo. The buyer picks one combination. Stock goes down when an order is **paid**, not when it is placed.

## Traps first

| Trap | Detail |
|---|---|
| Two units | Catalogue prices (owner API and `bound`) are whole currency (`9500`). Cart, checkout and order amounts are minor units (`950000`). |
| `offering_id` means two things | In a **cart** line it is the id to buy (the combination's id). In an **order** line `offering_id` is the item and `variant_id` the combination. |
| `options` shape differs | Owner: `price` number, `stock`, `image_id`. Public: `price` `{amount, currency}`, `available`, `imageUrl`, never the count. |
| `null` or absent | Owner responses always have `options` (`null` without). Public data has `options` and `priceFrom` only when they apply. Order lines have `variant_id` only for combinations. |
| Three error shapes | Owner rules `{code, message, errors?}`; owner auth `{detail}`; public `{error: {code, message}}`. |

## Dashboard

All routes need a tenant admin bearer token. Saving needs the same plan access as editing an item.

### `PUT /api/v1/offerings/{id}/options` (replaces the whole set)

Request [02]:

```json
{
  "names": [
    "Size",
    "Colour"
  ],
  "variants": [
    {
      "values": [
        "L",
        "Red"
      ],
      "price": 9500,
      "stock": 2,
      "image_id": "<photo id>"
    },
    {
      "values": [
        "M",
        "Red"
      ],
      "price": 9000,
      "stock": 5
    },
    {
      "values": [
        "S",
        "Red"
      ],
      "price": 8500,
      "stock": 0
    }
  ]
}
```

Response 200 [02] (the full item, trimmed here):

```json
{
  "data": {
    "id": "<item id>",
    "price_mode": "from",
    "price": 8500,
    "availability": "in_stock",
    "options": {
      "names": [
        "Size",
        "Colour"
      ],
      "variants": [
        {
          "id": "<L variant id>",
          "values": [
            "L",
            "Red"
          ],
          "price": 9500,
          "stock": 2,
          "image_id": "<photo id>"
        },
        {
          "id": "<M variant id>",
          "values": [
            "M",
            "Red"
          ],
          "price": 9000,
          "stock": 5,
          "image_id": null
        },
        {
          "id": "<S variant id>",
          "values": [
            "S",
            "Red"
          ],
          "price": 8500,
          "stock": 0,
          "image_id": null
        }
      ]
    }
  }
}
```

Rules:

* `price` and `price_mode` of an item with options are the server's: lowest price, `from`.
* **Send `id` for every row the item already has** (from `options.variants[].id`), and no `id` for a new
  row. The row then keeps its id (which carts hold), count and photo through a renamed value, an added or
  swapped option, or two rows trading values. A row without `id` is matched by its values, ignoring case;
  if nothing matches it is a new row.
* **A new row on an item that already has options must send `stock`** (`null` for not counted), or it is a
  422 `stock_required`. The first save of an item without options may leave it out (not counted).
* Values of one option that differ only in case are stored with the first spelling in the request
  (`Red`, `red` become `Red`). Read the response back rather than keeping what was typed.
* **`stock`: leave the key out to keep the count; `null` means not counted; a number sets it.** Send `stock`
  only for rows the owner changed, or an open editor will overwrite what orders have taken.
* `image_id` follows the same rule (left out keeps it, `null` removes it). It must be a photo of this item.
* A combination matched by no row is deleted.
* Up to 2 names (30 characters), 60 combinations an item (values 40 characters), 1,000 a tenant.
* Sending the same body again is safe.

The edit below [26] shows it. After orders took both L shirts, this was sent:

```json
{
  "names": [
    "Size",
    "Colour"
  ],
  "variants": [
    {
      "id": "<L variant id>",
      "values": [
        "Large",
        "Red"
      ],
      "price": 9900
    },
    {
      "values": [
        "XL",
        "Red"
      ],
      "price": 9900,
      "stock": 4
    }
  ]
}
```

"Large" is the old L: same id, count (0) and photo; M and S are gone; XL is new:

```json
{
  "data": {
    "price_mode": "from",
    "price": 9900,
    "options": {
      "names": [
        "Size",
        "Colour"
      ],
      "variants": [
        {
          "id": "<L variant id>",
          "values": [
            "Large",
            "Red"
          ],
          "price": 9900,
          "stock": 0,
          "image_id": "<photo id>"
        },
        {
          "id": "<uuid>",
          "values": [
            "XL",
            "Red"
          ],
          "price": 9900,
          "stock": 4,
          "image_id": null
        }
      ]
    }
  }
}
```

### Removing the options

Send empty lists with the price the item should have again [28]. Without `price_mode` (and a price, for
`fixed`) it is a 422 with `price_mode_required` or `price_required`.

```json
{
  "names": [],
  "variants": [],
  "price_mode": "fixed",
  "price": 9000
}
```

The response has `"options": null`, `"price_mode": "fixed"`, `"price": 9000`.

### Errors

422 [04] (field paths point at the row):

```json
{
  "code": "validation",
  "message": "Some fields are not valid.",
  "errors": [
    {
      "field": "variants.0.price",
      "code": "price_out_of_range"
    },
    {
      "field": "variants.0.stock",
      "code": "stock_invalid"
    },
    {
      "field": "variants.1.values",
      "code": "duplicate"
    },
    {
      "field": "variants.1.image_id",
      "code": "image_not_found"
    }
  ]
}
```

| `field` | `code` |
|---|---|
| `names` | `required`, `duplicate` |
| `names.N` | `required`, `too_long` |
| `variants` | `required`, `too_many_variants` [05] |
| `variants.N.values` | `wrong_number_of_values`, `required`, `too_long`, `duplicate` |
| `variants.N.id` | `variant_not_found` (not a row of this item: refetch it), `duplicate` (two rows with one id) |
| `variants.N.price` | `price_out_of_range` |
| `variants.N.stock` | `stock_invalid`, `stock_required` (a new row on an item that has options) |
| `variants.N.image_id` | `image_not_found` |

A rename sent without the row's `id` [29]:

```json
{
  "names": [
    "Size",
    "Colour"
  ],
  "variants": [
    {
      "values": [
        "Large",
        "Red"
      ],
      "price": 9900
    }
  ]
}
```

```json
{
  "code": "validation",
  "message": "Some fields are not valid.",
  "errors": [
    {
      "field": "variants.0.stock",
      "code": "stock_required"
    }
  ]
}
```

Wrong ids [30] (the second row repeats the first id, the third is unknown):

```json
{
  "code": "validation",
  "message": "Some fields are not valid.",
  "errors": [
    {
      "field": "variants.1.id",
      "code": "duplicate"
    },
    {
      "field": "variants.2.id",
      "code": "variant_not_found"
    }
  ]
}
```

Every one of these has `code` `validation` and `message` "Some fields are not valid."; tell them apart by
`errors[].field` and `errors[].code`.

409, the tenant limit [06]:

```json
{
  "code": "offering_variant_limit",
  "message": "You can have 1,000 option combinations across all items. 998 are used by other items, so this item can have 2.",
  "limit": 1000,
  "used": 998
}
```

409 when `PATCH /offerings/{id}` sends `price` or `price_mode` for an item with options [03]. **Hide the price
field for such items and leave both keys out of the PATCH.**

```json
{
  "code": "offering_has_options",
  "message": "This item has options, so its price comes from them. Change the option prices."
}
```

| Status | Body | When |
|---|---|---|
| 404 | `{"code": "offering_not_found", "message": "Offering not found"}` [07] | unknown item, or another tenant's |
| 403 | `{"detail": "Not enough permissions. Tenant admin access required."}` [08] | not a tenant admin |
| 401 | `{"detail": "Could not validate credentials"}` [09] | no or bad token |

### CSV import

The price of an item with options is never changed. The row is updated and carries a note. Show it.

Preview [10], one row:

```json
{
  "row": 1,
  "status": "update",
  "parsed": {
    "kind": "product",
    "name": "Adire shirt",
    "price_mode": "from",
    "price": 8500,
    "availability": "in_stock",
    "category": null,
    "description": "Hand dyed adire",
    "keywords": null,
    "price_note": null,
    "quantity": null,
    "negotiable": false,
    "external_ref": null
  },
  "errors": [],
  "notes": [
    {
      "field": "price",
      "code": "offering_has_options"
    }
  ],
  "target": "#1"
}
```

Apply [11]; `notes` is there only when some row has one:

```json
{
  "data": {
    "created": 0,
    "updated": 1,
    "skipped": 0,
    "errors": [],
    "notes": [
      {
        "row": 1,
        "notes": [
          {
            "field": "price",
            "code": "offering_has_options"
          }
        ]
      }
    ]
  }
}
```

### Orders

`GET /api/v1/site-orders/{id}` [22]:

```json
{
  "data": {
    "id": "<order id>",
    "reference": "lo-<reference>",
    "status": "paid",
    "amount_minor": 950000,
    "items": [
      {
        "qty": 1,
        "name": "Adire shirt (L, Red)",
        "variant_id": "<L variant id>",
        "offering_id": "<item id>",
        "line_amount_minor": 950000,
        "unit_amount_minor": 950000
      }
    ],
    "oversold": true,
    "stage": "received"
  }
}
```

* Every order now has `oversold`. It is `true` when a line asked for more than was left, **or for an
  option the item no longer has** when the payment arrived. Show a clear badge, for example "Check stock".
  The buyer has paid; the owner must restock or refund by hand. Nothing refunds automatically.
* The CSV export has a last column `oversold` (`yes` or empty) [23].
* The "paid order" email to the owner then says [24]: "This order is for more than you had in stock, or
  for an option that is no longer listed. Check your stock, and refund the buyer for anything you cannot
  send."
* Cancelling an order does not put stock back.

## Renderer

### Catalogue data: send `X-Renderer-Features: options`

On `GET /public/sites/by-host` and the version preview. With it [12]:

```json
{
  "id": "<item id>",
  "name": "Adire shirt",
  "description": "Hand dyed adire",
  "price": {
    "amount": 8500,
    "currency": "NGN"
  },
  "imageUrl": "https://res.cloudinary.com/example/image/upload/v1/luran/offerings/shirt-red.jpg",
  "category": null,
  "available": true,
  "updatedAt": "2027-01-02T11:18:39Z",
  "priceFrom": true,
  "options": {
    "names": [
      "Size",
      "Colour"
    ],
    "variants": [
      {
        "id": "<L variant id>",
        "values": [
          "L",
          "Red"
        ],
        "price": {
          "amount": 9500,
          "currency": "NGN"
        },
        "available": true,
        "imageUrl": "https://res.cloudinary.com/example/image/upload/v1/luran/offerings/shirt-red.jpg"
      },
      {
        "id": "<M variant id>",
        "values": [
          "M",
          "Red"
        ],
        "price": {
          "amount": 9000,
          "currency": "NGN"
        },
        "available": true,
        "imageUrl": null
      },
      {
        "id": "<S variant id>",
        "values": [
          "S",
          "Red"
        ],
        "price": {
          "amount": 8500,
          "currency": "NGN"
        },
        "available": false,
        "imageUrl": null
      }
    ]
  }
}
```

Without it [13], an item with options has no price, so there must be no cart button:

```json
{
  "id": "<item id>",
  "name": "Adire shirt",
  "description": "Hand dyed adire",
  "price": null,
  "imageUrl": "https://res.cloudinary.com/example/image/upload/v1/luran/offerings/shirt-red.jpg",
  "category": null,
  "available": true,
  "updatedAt": "2027-01-02T11:18:39Z"
}
```

### Every photo of an item: `X-Renderer-Features: options, gallery`

The header lists features, comma separated. With `gallery`, each item of `bound.offerings` also has
`images`: every photo, the cover first (the same address as `imageUrl`), at most 20, `[]` for an item
with none. Without it the key is **absent** and the body is otherwise as above. It works with or without
`options`. Both keys of an item with two photos, from capture [31] (the rest of the item is as in [12]):

```json
{
  "imageUrl": "https://res.cloudinary.com/example/image/upload/v1/luran/offerings/shirt-red.jpg",
  "images": [
    "https://res.cloudinary.com/example/image/upload/v1/luran/offerings/shirt-red.jpg",
    "https://res.cloudinary.com/example/image/upload/v1/luran/offerings/shirt-back.jpg"
  ]
}
```

* `available: false` on a combination: show "Sold out". On the item: every combination is sold out, or the
  owner marked the item out of stock.
* `imageUrl` is `null` when the combination has no photo of its own: keep the item's photo.
* Put the **combination id** in the cart. Never the item id when `options` is present.

### Quote and checkout

Same routes, headers and idempotency rules as before; only the id differs. Request [14]:

```json
{
  "items": [
    {
      "offering_id": "<L variant id>",
      "qty": 2
    },
    {
      "offering_id": "<M variant id>",
      "qty": 1
    }
  ],
  "buyer": "<buyer: name, phone, email, address, note>"
}
```

(`buyer` is shortened in the captures; send it as before.) Response [14]:

```json
{
  "currency": "NGN",
  "items_minor": 2800000,
  "discount_minor": 0,
  "delivery_minor": 0,
  "total_minor": 2800000,
  "lines": [
    {
      "name": "Adire shirt (L, Red)",
      "qty": 2,
      "unit_amount_minor": 950000,
      "line_amount_minor": 1900000
    },
    {
      "name": "Adire shirt (M, Red)",
      "qty": 1,
      "unit_amount_minor": 900000,
      "line_amount_minor": 900000
    }
  ],
  "delivery_options": [],
  "pickup_enabled": false,
  "delivery_unavailable": false,
  "delivery": null,
  "discount": null,
  "discount_error": null
}
```

Checkout answers 201 `{"authorization_url": "https://checkout.paystack.com/04b72477", "reference": "lo-<reference>"}` [15] (mock Paystack address).

| Status and code | When | What the page does |
|---|---|---|
| 422 `not_purchasable` | the item's own id was sent | show the message; drop the line |
| 422 `out_of_stock` | more than is left, or sold out | show the message; let the buyer lower the quantity or remove it |
| 422 `unknown_offering` | removed, hidden or unknown id | show the message; drop the line |
| 409 `price_changed` | total differs from `expected_total_minor` | re-quote and show the new total |

```json
{"error": {"code": "not_purchasable", "message": "Adire shirt comes in more than one option. Remove it from your cart, choose one in the shop, and try again."}}
```

```json
{"error": {"code": "out_of_stock", "message": "Adire shirt (L, Red) does not have enough in stock."}}
```

```json
{"error": {"code": "unknown_offering", "message": "One of the items in your cart is no longer for sale. Remove it, or refresh the page, and try again."}}
```

```json
{"error": {"code": "price_changed", "message": "The price of something in your cart changed. Check the new total, then pay."}}
```

The `out_of_stock` message is `<line name> does not have enough in stock.` and never says how many are left.
A line name can be up to 205 characters.

An unpaid order holds no stock, so two buyers can both pay for the last one. The second order is still
accepted and marked for the owner; the buyer sees a normal paid order.

## Verification

| Behaviour | Checked |
|---|---|
| Save, edit, remove options; `id` matching, `stock_required`, wrong ids; validation, limits, roles; PATCH refusal; import notes | captured, and tests |
| Values differing only in case; rows trading values; a removed option flagging a paid order | tests only |
| Public data with and without the header | captured, and tests (schema validated) |
| `images` with `gallery`, on by-host and the version preview | by-host captured; both routes tested |
| Quote, checkout, every refusal above | captured, and tests |
| Stock down on payment, oversold flag, order view, CSV, email text | captured with a mock Paystack, and tests |
| Deleting a photo clears the combination's `image_id`; idempotent retry with the same combination | tests only |
| Two payments racing for the last one | tests only (real row locks) |
| A real Paystack charge, a real photo upload, a real email, the renderer or dashboard against this API | **not verified** |
