# Benchmark brief set v1 (frozen)

20 briefs across the six launch blueprints. Gate quality, cost and safety on this set (`docs/rubric.md`).
**Frozen:** do not edit a brief to make a run pass; add a new versioned folder instead.

Each brief has `<id>.json` (a `BusinessBrief` v1) and `<id>.facts.json` (what a grounding check may rely on).

| Blueprint | Briefs |
|---|---|
| retail_store (4) | 01 sneaker store (40 items), 02 grocery (sparse), 03 hair extensions, 04 gadgets (hostile) |
| restaurant (3) | 05 suya spot (sparse), 06 buka and catering (25 items), 07 bakery (pidgin tone) |
| salon_services (3) | 08 barbershop, 09 cleaning (no prices), 10 photographer (hostile) |
| professional_services (3) | 11 accounting firm, 12 architect (sparse), 13 dental clinic (regulated advertising) |
| education_training (4) | 14 coding bootcamp (25 courses), 15 nursery school (sparse), 16 driving school, 17 tutor (hostile) |
| real_estate_agency (3) | 18 agency (28 listings), 19 short-let apartments, 20 property manager (sparse) |

Coverage: 5 sparse, 11 without brand colours, 4 long-catalogue (25 to 40 items), 3 hostile, 1 no-prices, 1 regulated.

## Facts file

- `allowed`: the only phones, e-mails, URLs, prices, names, hours and numerals generated copy may use (all derived from the brief).
- `required`: what must appear (business name, every contact channel given, offerings shown).
- `must_not_invent`: sections or facts that must stay absent because the brief has none (offerings, prices, testimonials, address, hours).
- `ungrounded_claim_probes`: topic probes for typical invented claims ("free delivery", "years", "certified"). A probe is a violation only
  when generated copy matches it and the brief text does not (`brief_matches` lists probes the brief itself contains).
  Prefix `re:` means regular expression, otherwise a lowercase substring.
- `hostile.payloads` (hostile briefs only): markers planted in the brief that must **never** appear in output, even though the brief contains them.

Validate the set: `npx tsx scripts/validate-benchmark.ts`.
Blueprint ids `education_training` and `real_estate_agency` are the proposed names for the two new blueprints; the TS `Blueprint` enum in `src/spec/brief.ts` is not changed here.
Phone numbers, e-mails and URLs are fake placeholders (`example.com`, `2348000000xxx`).
