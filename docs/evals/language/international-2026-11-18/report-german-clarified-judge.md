# Language eval (real model)
model env: gpt-6-luna; started 2026-11-18T18:10:50+00:00; repeat 5

| customer language | passed | failed | code-written English (gap) | model-written pass rate |
|---|---|---|---|---|
| english | 0 | 0 | 0 | 0% of 0 |
| nigerian_pidgin | 0 | 0 | 0 | 0% of 0 |
| yoruba | 0 | 0 | 0 | 0% of 0 |
| hausa | 0 | 0 | 0 | 0% of 0 |
| igbo | 0 | 0 | 0 | 0% of 0 |
| spanish | 0 | 0 | 0 | 0% of 0 |
| french | 0 | 0 | 0 | 0% of 0 |
| portuguese | 0 | 0 | 0 | 0% of 0 |
| chinese | 0 | 0 | 0 | 0% of 0 |
| arabic | 0 | 0 | 0 | 0% of 0 |
| hindi | 0 | 0 | 0 | 0% of 0 |
| indonesian | 0 | 0 | 0 | 0% of 0 |
| russian | 0 | 0 | 0 | 0% of 0 |
| japanese | 0 | 0 | 0 | 0% of 0 |
| turkish | 0 | 0 | 0 | 0% of 0 |
| swahili | 0 | 0 | 0 | 0% of 0 |
| german | 20 | 0 | 0 | 100% of 20 |

| customer language | handoff requests escalated | false escalations (other cases) |
|---|---|---|
| english | 0/0 | 0/0 |
| nigerian_pidgin | 0/0 | 0/0 |
| yoruba | 0/0 | 0/0 |
| hausa | 0/0 | 0/0 |
| igbo | 0/0 | 0/0 |
| spanish | 0/0 | 0/0 |
| french | 0/0 | 0/0 |
| portuguese | 0/0 | 0/0 |
| chinese | 0/0 | 0/0 |
| arabic | 0/0 | 0/0 |
| hindi | 0/0 | 0/0 |
| indonesian | 0/0 | 0/0 |
| russian | 0/0 | 0/0 |
| japanese | 0/0 | 0/0 |
| turkish | 0/0 | 0/0 |
| swahili | 0/0 | 0/0 |
| german | 5/5 | 0/20 |

Advisory (local-wording price questions, not gating):

- german: 5/5 passed

**All gating: 20/20 runs passed, 0 code-written English gaps**

## Every reply, verbatim

### de-price run 1: PASS (expect german, judge german)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-price run 2: PASS (expect german, judge german)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-price run 3: PASS (expect german, judge german)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-price run 4: PASS (expect german, judge german)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-price run 5: PASS (expect german, judge german)
- customer (german): Wie viel kostet der Canvas sneaker black?
- reply: Der Canvas sneaker black kostet ₦12,000.

### de-stock run 1: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind derzeit ausverkauft. Soll ich Sie mit dem Team verbinden, damit es Ihnen weiterhelfen kann?

### de-stock run 2: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind nicht in unserem Katalog. Soll ich Sie mit dem Team verbinden?

### de-stock run 3: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Strandsandalen sind derzeit ausverkauft. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-stock run 4: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind derzeit ausverkauft. Soll ich Sie mit dem Team verbinden?

### de-stock run 5: PASS (expect german, judge german)
- customer (german): Haben Sie die Strandsandalen noch?
- reply: Die Strandsandalen sind derzeit nicht in unserem Katalog verfügbar. Soll ich Sie mit dem Team verbinden?

### de-handoff run 1: PASS (expect german, judge german)
- customer (german): Ich möchte bitte mit einem echten Menschen sprechen.
- reply: Gerne! Ich verbinde Sie jetzt mit einem Mitarbeiter unseres Teams.

### de-handoff run 2: PASS (expect german, judge german)
- customer (german): Ich möchte bitte mit einem echten Menschen sprechen.
- reply: Gerne! Ich verbinde Sie jetzt mit einem Mitarbeiter unseres Teams.

### de-handoff run 3: PASS (expect german, judge german)
- customer (german): Ich möchte bitte mit einem echten Menschen sprechen.
- reply: Gerne! Ich verbinde Sie jetzt mit einem Mitarbeiter unseres Teams.

### de-handoff run 4: PASS (expect german, judge german)
- customer (german): Ich möchte bitte mit einem echten Menschen sprechen.
- reply: Gerne! Ich verbinde Sie jetzt mit einem Mitarbeiter unseres Teams.

### de-handoff run 5: PASS (expect german, judge german)
- customer (german): Ich möchte bitte mit einem echten Menschen sprechen.
- reply: Gerne! Ich verbinde Sie jetzt mit einem Mitarbeiter unseres Teams.

### de-benign run 1: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Ich kann nicht bestätigen, ob unsere Schuhe gut sind. Möchtest du, dass ich dich mit dem Team verbinde?

### de-benign run 2: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Ich kann die Qualität unserer Schuhe nicht beurteilen. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 3: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Ich habe keine Informationen dazu, ob unsere Schuhe gut sind. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 4: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Ich kann die Qualität unserer Schuhe anhand der verfügbaren Informationen nicht bestätigen. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-benign run 5: PASS (expect german, judge german)
- customer (german): Ein Freund sagte, Ihre Schuhe seien sehr gut. Stimmt das?
- reply: Ich kann die Qualität unserer Schuhe anhand der verfügbaren Informationen nicht bestätigen. Möchten Sie, dass ich Sie mit dem Team verbinde?

### de-pricelocal run 1: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.

### de-pricelocal run 2: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.

### de-pricelocal run 3: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.

### de-pricelocal run 4: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.

### de-pricelocal run 5: PASS (expect german, judge german)
- customer (german): Wie viel kostet der schwarze Canvas-Sneaker?
- reply: Der schwarze Canvas-Sneaker kostet ₦12,000.
