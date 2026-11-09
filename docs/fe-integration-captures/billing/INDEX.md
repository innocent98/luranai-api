# Dual-currency billing: live captures

Real requests and responses from the billing backend, recorded by `scripts/capture_billing.py` against a locally running app on a scratch Postgres database and Redis, with FAKE provider servers (nothing real: no production, no Paystack, no Flutterwave, no e-mail).

Each file is `{description, note?, request, response, redacted?}`. Bodies are verbatim. Only secrets are replaced with `"<redacted>"` (token and cookie values, the Paystack signature, the bearer token); placeholder values (the Flutterwave `verif-hash`, e-mails at example.com) are kept. IDs, references and timestamps are the scratch database's own, i.e. placeholders.

## Captures

| File | Call | Status | What it shows |
|---|---|---|---|
| `01-platform-admin-login.json` | `POST /api/v1/platform/auth/login` | 200 | Platform super admin signs in (cookies set; the body also carries the access token). |
| `02-plans-ngn.json` | `GET /api/v1/subscription/plans` | 200 | Public plans in NGN (no auth). Legacy *_kobo / *_naira fields are always NGN. |
| `03-plans-usd.json` | `GET /api/v1/subscription/plans` | 200 | Public plans in USD: monthly_price / annual_price are cents. The legacy *_kobo / *_naira fields STILL carry NGN values on this response. |
| `04-plans-default-no-currency.json` | `GET /api/v1/subscription/plans` | 200 | No currency query: the response is NGN (backward compatibility). |
| `05-plans-invalid-currency.json` | `GET /api/v1/subscription/plans` | 422 | An unsupported currency is a 422 (FastAPI validation shape). |
| `06-plans-usd-checkout-unavailable.json` | `GET /api/v1/subscription/plans` | 200 | USD plans while USD card checkout is switched off (BILLING_PROVIDER_USD blank): checkout_available is false on every plan. |
| `07-signup-ng.json` | `POST /api/v1/auth/register-company` | 201 | Signup with signup_country NG: the tenant starts with billing_currency NGN. |
| `08-signup-us.json` | `POST /api/v1/auth/register-company` | 201 | Signup with signup_country US: the tenant starts with billing_currency USD. |
| `09-signup-invalid-country.json` | `POST /api/v1/auth/register-company` | 201 | Signup with an unusable signup_country: ignored, never a 422; the tenant is USD (a missing or unusable country means USD). |
| `10-signup-pricing-currency-rejected.json` | `POST /api/v1/auth/register-company` | 422 | The retired pricing_currency field is rejected: the body forbids unknown fields (422). |
| `11-my-subscription-trial-ng.json` | `GET /api/v1/subscription/my-subscription` | 200 | Trial tenant that signed up from NG: NGN. billing_currency_locked is false (no active paid subscription). |
| `12-my-subscription-trial-us.json` | `GET /api/v1/subscription/my-subscription` | 200 | Trial tenant that signed up from US: USD. billing_currency_locked is false (no active paid subscription). |
| `13-my-subscription-trial-invalid-country.json` | `GET /api/v1/subscription/my-subscription` | 200 | Trial tenant, signup country unusable. billing_currency_locked is false (no active paid subscription). |
| `14-my-subscription-usd-checkout-unavailable.json` | `GET /api/v1/subscription/my-subscription` | 200 | A USD tenant while USD card checkout is switched off: checkout_available is false. |
| `15-init-invalid-tier.json` | `POST /api/v1/subscription/upgrade/initialize` | 400 | Error: an unknown tier (a plain string detail). |
| `16-init-invalid-cycle.json` | `POST /api/v1/subscription/upgrade/initialize` | 400 | Error: an unknown billing cycle (a plain string detail). |
| `17-init-ngn-checkout-country-ng.json` | `POST /api/v1/subscription/upgrade/initialize` | 200 | Start checkout from Nigeria: NGN on Paystack. access_code is set; amount is kobo. |
| `18-verify-paystack-before-webhook.json` | `POST /api/v1/subscription/upgrade/verify` | 200 | Paystack verify right after the redirect. Paystack's own view says success, but the webhook has NOT settled yet. |
| `19-my-subscription-ng-before-webhook.json` | `GET /api/v1/subscription/my-subscription` | 200 | my-subscription is the authority: the tenant is still on trial although verify said success (the Paystack webhook settles). |
| `20-webhook-paystack-bad-signature.json` | `POST /api/v1/webhooks/paystack` | 400 | Paystack webhook with a wrong signature: 400. |
| `21-webhook-paystack-charge-success.json` | `POST /api/v1/webhooks/paystack` | 200 | Paystack charge.success settles the NGN checkout (card country US: raises the non_ng_card_on_naira review flag, the payment stands). |
| `22-webhook-paystack-charge-success-replay.json` | `POST /api/v1/webhooks/paystack` | 200 | The same event again: already_processed. |
| `23-webhook-paystack-subscription-create.json` | `POST /api/v1/webhooks/paystack` | 200 | Paystack subscription.create stores the subscription code on the payment row. |
| `24-my-subscription-paid-ngn.json` | `GET /api/v1/subscription/my-subscription` | 200 | Paid NGN tenant: billing_provider paystack, billing_currency_locked true, current_plan_price in kobo. |
| `25-init-ngn-lock-ignores-checkout-country.json` | `POST /api/v1/subscription/upgrade/initialize` | 200 | The soft lock: a paid NGN tenant upgrading with checkout_country US stays NGN/Paystack. |
| `26-init-ngn-same-tier-400.json` | `POST /api/v1/subscription/upgrade/initialize` | 400 | Error: an active tenant cannot initialise a lower or equal tier (a plain string detail; use the downgrade flow for a lower one). |
| `27-init-checkout-country-ng-overrides-signup-currency.json` | `POST /api/v1/subscription/upgrade/initialize` | 200 | A trial tenant that signed up from the US starts checkout from Nigeria: the request country wins, so this checkout is NGN on Paystack. |
| `28-init-usd-default-no-country.json` | `POST /api/v1/subscription/upgrade/initialize` | 200 | No checkout_country at all: the answer is USD on Flutterwave (default to USD), even for a tenant whose signup country was unusable. access_code is null. |
| `29-init-usd-checkout-country-us.json` | `POST /api/v1/subscription/upgrade/initialize` | 200 | Start checkout from the US: USD on Flutterwave. amount is cents; access_code is null. |
| `30-verify-usd-missing-transaction-id.json` | `POST /api/v1/subscription/upgrade/verify` | 400 | Error: Flutterwave needs transaction_id; without it the call is a 400 invalid_transaction. |
| `31-verify-usd-malformed-transaction-id.json` | `POST /api/v1/subscription/upgrade/verify` | 400 | Error: a transaction_id that is not digits is a 400 invalid_transaction. |
| `32-verify-unknown-reference.json` | `POST /api/v1/subscription/upgrade/verify` | 404 | Error: a reference that does not exist: 404 with a plain string detail. |
| `33-verify-other-tenants-reference.json` | `POST /api/v1/subscription/upgrade/verify` | 403 | Error: another tenant's reference: 403 with a plain string detail. |
| `34-verify-usd-provider-does-not-know-transaction.json` | `POST /api/v1/subscription/upgrade/verify` | 502 | Provider failure on verify: 502 and detail is an OBJECT {code, message}. Here the fake Flutterwave answers 404 for a transaction id it has never seen; any provider error ends in the same body. |
| `35-verify-usd-pending.json` | `POST /api/v1/subscription/upgrade/verify` | 200 | The provider says the charge is still pending: 200 with status pending. Poll again; do not show a result yet. |
| `36-verify-usd-success.json` | `POST /api/v1/subscription/upgrade/verify` | 200 | The charge succeeded: Luran re-verifies it with the provider and activates the plan immediately. subscription_code is null for Flutterwave. |
| `37-verify-usd-success-repeat.json` | `POST /api/v1/subscription/upgrade/verify` | 200 | Verify is idempotent: calling it again (or after the webhook) returns the same success. |
| `38-my-subscription-paid-usd.json` | `GET /api/v1/subscription/my-subscription` | 200 | Paid USD tenant: billing_provider flutterwave, billing_currency_locked true, current_plan_price in cents, subscription_ends_at includes a 3-day grace. |
| `39-init-usd-upgrade-credit-and-lock.json` | `POST /api/v1/subscription/upgrade/initialize` | 200 | A paid USD tenant upgrades mid-period AND sends checkout_country NG. The lock ignores the country (still USD/Flutterwave), and amount is LOWER than the professional price (4000): the unused part of the lite period is credited. |
| `40-verify-usd-upgrade-success.json` | `POST /api/v1/subscription/upgrade/verify` | 200 | Verify settles the credited upgrade: amount is the credited first charge, tier is professional. |
| `41-my-subscription-usd-after-upgrade.json` | `GET /api/v1/subscription/my-subscription` | 200 | After the upgrade: professional, active, the period restarted. |
| `42-init-usd-lower-tier-400.json` | `POST /api/v1/subscription/upgrade/initialize` | 400 | Error: an active USD tenant cannot initialise a lower tier (plain string detail). |
| `43-init-usd-for-mismatch.json` | `POST /api/v1/subscription/upgrade/initialize` | 200 | Start a growth checkout (used next to show a payment that does not match). |
| `44-verify-usd-payment-mismatch.json` | `POST /api/v1/subscription/upgrade/verify` | 409 | The provider's charge (1.00 USD) does not match the checkout: 409 payment_mismatch, nothing is activated, the row is marked failed. If the customer really paid, this is a manual refund: show the support message. |
| `45-init-usd-provider-error.json` | `POST /api/v1/subscription/upgrade/initialize` | 502 | Provider failure on initialize: 502 and detail is an OBJECT {code, message} (not a string). Render detail.message when detail is an object. |
| `46-init-usd-checkout-unavailable.json` | `POST /api/v1/subscription/upgrade/initialize` | 503 | USD card checkout switched off: 503 and detail is an OBJECT with code checkout_unavailable. Show 'Contact us' instead of a checkout button. |
| `47-cancel-trial-400.json` | `POST /api/v1/subscription/cancel` | 400 | Error: a trial cannot be cancelled (plain string detail). |
| `48-cancel-usd.json` | `POST /api/v1/subscription/cancel` | 200 | USD cancel: always end of period (immediate is ignored). Renewals stop at the provider, access continues to ends_at, refund_eligible false. can_reactivate_until is returned but there is NO reactivation endpoint. |
| `49-cancel-usd-repeat.json` | `POST /api/v1/subscription/cancel` | 200 | A repeated cancel is harmless: the same outcome, no second provider call. |
| `50-my-subscription-usd-after-cancel.json` | `GET /api/v1/subscription/my-subscription` | 200 | After a USD cancel the status is STILL active; only subscription_ends_at moved (to the end of the paid period, without the 3-day grace). |
| `51-cancel-usd-subscription-not-found.json` | `POST /api/v1/subscription/cancel` | 200 | USD cancel when no provider subscription can be found: still 200 and access runs to the period end, but provider_cancel is not_found and message ends with a notice. Show message to the customer: renewals may have to be stopped by support. |
| `52-downgrade-usd-same-tier-400.json` | `POST /api/v1/subscription/downgrade` | 400 | Error: downgrading to the current tier (a plain string detail). |
| `53-downgrade-usd-invalid-target-400.json` | `POST /api/v1/subscription/downgrade` | 400 | Error: a USD downgrade target must be lite, professional or growth (plain string). |
| `54-downgrade-usd-provider-error.json` | `POST /api/v1/subscription/downgrade` | 502 | Provider failure while stopping renewals: 502 and detail is an OBJECT; nothing changed. |
| `55-downgrade-usd.json` | `POST /api/v1/subscription/downgrade` | 200 | USD downgrade is SCHEDULED for the period end: the tier stays growth until effective_at; checkout_required is true; next_billing_amount / next_billing_currency are the new plan's price. |
| `56-my-subscription-usd-downgrade-scheduled.json` | `GET /api/v1/subscription/my-subscription` | 200 | After scheduling the downgrade the tenant is still growth/active. |
| `57-init-usd-after-downgrade-before-period-end.json` | `POST /api/v1/subscription/upgrade/initialize` | 400 | Before the period ends the tenant cannot buy the smaller plan: 400 (plain string). |
| `58-init-usd-after-period-end-smaller-plan.json` | `POST /api/v1/subscription/upgrade/initialize` | 200 | After the period ended the tenant checks out on the smaller plan at the full price (no credit). |
| `59-verify-usd-smaller-plan-success.json` | `POST /api/v1/subscription/upgrade/verify` | 200 | Verify settles the smaller plan. |
| `60-webhook-flutterwave-bad-hash.json` | `POST /api/v1/webhooks/flutterwave` | 401 | Wrong verif-hash: 401 and a {error} body (not {detail}). |
| `61-webhook-flutterwave-missing-hash.json` | `POST /api/v1/webhooks/flutterwave` | 401 | No verif-hash header at all: the same 401. |
| `62-webhook-flutterwave-invalid-json.json` | `POST /api/v1/webhooks/flutterwave` | 400 | A body that is not JSON (with a valid hash): 400. |
| `63-webhook-flutterwave-missing-event.json` | `POST /api/v1/webhooks/flutterwave` | 400 | A JSON body without an event name (valid hash): 400. |
| `64-webhook-flutterwave-provider-down.json` | `POST /api/v1/webhooks/flutterwave` | 500 | The provider cannot be reached to re-verify the charge: 500 so Flutterwave retries. |
| `65-webhook-flutterwave-initial-charge.json` | `POST /api/v1/webhooks/flutterwave` | 200 | charge.completed for a checkout we know: re-verified with the provider, then settled (the webhook can land before the customer's redirect verify). |
| `66-webhook-flutterwave-duplicate-delivery.json` | `POST /api/v1/webhooks/flutterwave` | 200 | The same event again: already_processed (Flutterwave redelivers). |
| `67-verify-usd-after-webhook.json` | `POST /api/v1/subscription/upgrade/verify` | 200 | The customer's redirect verify after the webhook already settled: still 200 success. |
| `68-my-subscription-wh-before-renewal.json` | `GET /api/v1/subscription/my-subscription` | 200 | Before the renewal webhook (the period was back-dated 30 days through the scratch DB: it started 30 days ago and its 3-day grace ends in 3 days). |
| `69-webhook-flutterwave-renewal.json` | `POST /api/v1/webhooks/flutterwave` | 200 | A renewal charge (a tx_ref that is not one of our checkouts) is mapped to the tenant by the payer e-mail and moves the period forward. |
| `70-my-subscription-wh-after-renewal.json` | `GET /api/v1/subscription/my-subscription` | 200 | After the renewal webhook: subscription_starts_at / subscription_ends_at moved forward. |
| `71-webhook-flutterwave-renewal-duplicate.json` | `POST /api/v1/webhooks/flutterwave` | 200 | The renewal event again: already_processed. |
| `72-webhook-flutterwave-subscription-cancelled.json` | `POST /api/v1/webhooks/flutterwave` | 200 | subscription.cancelled for the tenant's recorded subscription: access continues to the end of the period. |
| `73-my-subscription-wh-after-cancel-event.json` | `GET /api/v1/subscription/my-subscription` | 200 | After the cancel event: subscription_ends_at is the end of the paid period. |
| `74-webhook-flutterwave-dispute-mapped.json` | `POST /api/v1/webhooks/flutterwave` | 200 | A dispute event naming one of our transactions: processed (holds the tenant's referral reward). |
| `75-webhook-flutterwave-dispute-unmapped.json` | `POST /api/v1/webhooks/flutterwave` | 200 | A dispute event that names none of our transactions: skipped, nothing held. |
| `76-webhook-flutterwave-unknown-event.json` | `POST /api/v1/webhooks/flutterwave` | 200 | Any other event name is acknowledged and ignored. |
| `77-enterprise-quote-usd-monthly.json` | `POST /api/v1/platform/pricing/enterprise/calculate` | 200 | Quote, USD 25 members monthly (super admin). |
| `78-enterprise-quote-ngn-annual.json` | `POST /api/v1/platform/pricing/enterprise/calculate` | 200 | Quote, NGN 25 members annual (annual is 10 x monthly). |
| `79-enterprise-quote-old-conversations-body.json` | `POST /api/v1/platform/pricing/enterprise/calculate` | 422 | The retired {conversations} body is a 422. |
| `80-enterprise-offer-get-404.json` | `GET /api/v1/platform/subscriptions/cedc5ca3-eeaf-4914-9e44-435144d62396/enterprise-offer` | 404 | GET the open offer when there is none: 404 offer_not_found. |
| `81-enterprise-offer-create-tenant-token-401.json` | `POST /api/v1/platform/subscriptions/cedc5ca3-eeaf-4914-9e44-435144d62396/enterprise-offer` | 401 | A tenant token on the platform endpoint: 401 (it fails the platform-admin check first). |
| `82-enterprise-offer-create-usd.json` | `POST /api/v1/platform/subscriptions/cedc5ca3-eeaf-4914-9e44-435144d62396/enterprise-offer` | 200 | Create an offer for a USD tenant: a custom Flutterwave plan; 200 (not 201). |
| `83-enterprise-offer-get-200.json` | `GET /api/v1/platform/subscriptions/cedc5ca3-eeaf-4914-9e44-435144d62396/enterprise-offer` | 200 | GET the open offer (the shape adds provider and status to my-subscription's). |
| `84-enterprise-offer-create-second-voids-first.json` | `POST /api/v1/platform/subscriptions/cedc5ca3-eeaf-4914-9e44-435144d62396/enterprise-offer` | 200 | A second offer for the same tenant voids the first and becomes the open one. |
| `85-enterprise-offer-create-members-too-large.json` | `POST /api/v1/platform/subscriptions/976888bd-df0f-4588-9a36-ddde213eecfa/enterprise-offer` | 422 | Error: members above the largest price that can be charged online: 422 members_too_large (annual NGN allows at most 666 members). |
| `86-enterprise-offer-create-ngn.json` | `POST /api/v1/platform/subscriptions/976888bd-df0f-4588-9a36-ddde213eecfa/enterprise-offer` | 200 | Create an offer for an NGN tenant: a custom Paystack plan, amount in kobo. |
| `87-enterprise-offer-create-checkout-unavailable.json` | `POST /api/v1/platform/subscriptions/7607cd85-9f8f-408e-9d09-49e21d3e9ba8/enterprise-offer` | 503 | Error: no card provider configured for the tenant's currency: 503. |
| `88-my-subscription-with-enterprise-offer.json` | `GET /api/v1/subscription/my-subscription` | 200 | A tenant with an open offer: enterprise_offer is {offer_id, currency, members, billing_cycle, amount, amount_display} (no provider/status). |
| `89-init-enterprise-without-offer-400.json` | `POST /api/v1/subscription/upgrade/initialize` | 400 | Error: enterprise checkout without an offer (a plain string detail). |
| `90-init-enterprise-wrong-cycle-400.json` | `POST /api/v1/subscription/upgrade/initialize` | 400 | Error: the billing_cycle must equal the offer's (plain string detail). |
| `91-init-enterprise-usd.json` | `POST /api/v1/subscription/upgrade/initialize` | 200 | Enterprise checkout for a USD offer: currency, provider, plan and amount come from the offer; checkout_country is ignored. |
| `92-init-enterprise-ngn.json` | `POST /api/v1/subscription/upgrade/initialize` | 200 | Enterprise checkout for an NGN offer: Paystack, access_code set, reference starts luran_ent_. |
| `93-verify-enterprise-usd-success.json` | `POST /api/v1/subscription/upgrade/verify` | 200 | Verify settles the Enterprise offer (Flutterwave). |
| `94-my-subscription-enterprise-after-payment.json` | `GET /api/v1/subscription/my-subscription` | 200 | After settlement: tier enterprise, enterprise_offer null (the offer is paid). |
| `95-enterprise-offer-create-replaces-pending-checkout.json` | `POST /api/v1/platform/subscriptions/7607cd85-9f8f-408e-9d09-49e21d3e9ba8/enterprise-offer` | 200 | A newer offer for the tenant whose checkout for the OLD offer is still open: the old offer becomes void. |
| `96-verify-enterprise-usd-refused-409.json` | `POST /api/v1/subscription/upgrade/verify` | 409 | The customer paid the checkout of the voided offer: Luran refuses it. 409 payment_mismatch, the row is marked failed, the tenant is not upgraded. A paid charge that is refused needs a manual refund: show the support message. |
| `97-my-subscription-after-refused-enterprise-payment.json` | `GET /api/v1/subscription/my-subscription` | 200 | After the refusal the tenant is unchanged (still trial) and shows the replacement offer. |
| `98-platform-tenants-list.json` | `GET /api/v1/platform/tenants` | 200 | Tenants list: billing_currency (never null) and billing_provider on every row. |
| `99-platform-tenant-detail.json` | `GET /api/v1/platform/tenants/6e6be0a5-90a6-4835-9c33-814dd5915ec4` | 200 | Tenant detail: billing_currency and billing_provider. |
| `100-platform-subscription-details-usd.json` | `GET /api/v1/platform/subscriptions/6e6be0a5-90a6-4835-9c33-814dd5915ec4` | 200 | Subscription details of a USD tenant: billing_currency_locked, revenue_by_currency (minor units) and total_revenue_naira (NGN payments only). |
| `101-platform-subscription-details-ngn.json` | `GET /api/v1/platform/subscriptions/cc71b8e6-1f36-43b3-b98d-426cb2822dcb` | 200 | Subscription details of an NGN tenant. |
| `102-financials-revenue-breakdown-usd.json` | `GET /api/v1/platform/financials/revenue-breakdown` | 200 | Revenue breakdown in USD. Money is a major-unit float in the requested currency; available_currencies lists the currencies that have payments. |
| `103-financials-payment-analytics-usd.json` | `GET /api/v1/platform/financials/payment-analytics` | 200 | Payment analytics in USD. Money is a major-unit float in the requested currency; available_currencies lists the currencies that have payments. |
| `104-financials-summary-usd.json` | `GET /api/v1/platform/financials/summary` | 200 | Financial summary in USD. Money is a major-unit float in the requested currency; available_currencies lists the currencies that have payments. |
| `105-financials-forecast-usd.json` | `GET /api/v1/platform/financials/forecast` | 200 | Forecast in USD. Money is a major-unit float in the requested currency; available_currencies lists the currencies that have payments. |
| `106-financials-summary-ngn-default.json` | `GET /api/v1/platform/financials/summary` | 200 | Financial summary with no currency: NGN. |
| `107-financials-invalid-currency.json` | `GET /api/v1/platform/financials/summary` | 422 | An unsupported report currency is a 422. |
| `108-analytics-revenue-mrr-by-currency.json` | `GET /api/v1/platform/analytics/revenue` | 200 | Revenue metrics: the legacy mrr / arr are NGN tenants only; mrr_by_currency has every currency in minor units. |
| `109-analytics-dashboard-summary.json` | `GET /api/v1/platform/analytics/dashboard` | 200 | The platform dashboard summary: its revenue block carries the legacy NGN-only mrr plus mrr_by_currency. |
| `110-billing-flags-list-open.json` | `GET /api/v1/platform/subscriptions/billing-flags` | 200 | Open review flags: the NGN tenant paid its first charge with a non-NG card. |
| `111-billing-flags-list-invalid-status.json` | `GET /api/v1/platform/subscriptions/billing-flags` | 422 | An unknown status filter is a 422. |
| `112-billing-flag-resolve.json` | `POST /api/v1/platform/subscriptions/billing-flags/801c27ba-da77-4c16-841a-f94468e3012d/resolve` | 200 | Resolve a flag: reviewed_by / reviewed_at / resolution (not resolved_*). |
| `113-billing-flag-resolve-again.json` | `POST /api/v1/platform/subscriptions/billing-flags/801c27ba-da77-4c16-841a-f94468e3012d/resolve` | 409 | Resolving a resolved flag: 409 already_resolved. |
| `114-billing-flag-resolve-unknown.json` | `POST /api/v1/platform/subscriptions/billing-flags/11111111-1111-4111-8111-111111111111/resolve` | 404 | Resolving an unknown flag: 404 flag_not_found. |
| `115-billing-flags-list-all.json` | `GET /api/v1/platform/subscriptions/billing-flags` | 200 | All flags (status=all), including the resolved one. |
| `116-platform-create-plain-admin.json` | `POST /api/v1/platform/auth/admins` | 201 | Super admin creates a plain ADMIN (used to show the 403). |
| `117-platform-plain-admin-login.json` | `POST /api/v1/platform/auth/login` | 200 | The plain ADMIN signs in. |
| `118-override-plain-admin-403.json` | `POST /api/v1/platform/subscriptions/7607cd85-9f8f-408e-9d09-49e21d3e9ba8/billing-currency` | 403 | Only a super admin may override: a plain ADMIN gets 403. |
| `119-override-invalid-currency-422.json` | `POST /api/v1/platform/subscriptions/7607cd85-9f8f-408e-9d09-49e21d3e9ba8/billing-currency` | 422 | An unsupported currency is a 422. |
| `120-override-unknown-tenant-404.json` | `POST /api/v1/platform/subscriptions/11111111-1111-4111-8111-111111111111/billing-currency` | 404 | Unknown tenant: 404 tenant_not_found. |
| `121-override-trial-tenant.json` | `POST /api/v1/platform/subscriptions/7607cd85-9f8f-408e-9d09-49e21d3e9ba8/billing-currency` | 200 | Override a tenant with no live subscription (a trial): 200, cancelled_subscription false, subscription_ends_at null. |
| `122-override-currency-unchanged-400.json` | `POST /api/v1/platform/subscriptions/7607cd85-9f8f-408e-9d09-49e21d3e9ba8/billing-currency` | 400 | The tenant already bills in that currency: 400 currency_unchanged. |
| `123-override-provider-error-502.json` | `POST /api/v1/platform/subscriptions/82f2f54f-4b5c-487a-a48d-773165d53822/billing-currency` | 502 | A live USD subscription whose provider cancel fails: 502 provider_error, nothing changed (detail is an object). |
| `124-override-live-usd-subscription.json` | `POST /api/v1/platform/subscriptions/82f2f54f-4b5c-487a-a48d-773165d53822/billing-currency` | 200 | A live USD subscription is cancelled at the provider and runs to the period end; the tenant re-subscribes in the new currency. cancelled_subscription true. |
| `125-override-live-ngn-subscription-first-attempt.json` | `POST /api/v1/platform/subscriptions/cc71b8e6-1f36-43b3-b98d-426cb2822dcb/billing-currency` | 502 | A live NGN (Paystack) subscription, first attempt: the code is read from our payment row, the e-mail token comes from Paystack, and the disable call is made. The answer is 502 provider_error although the (simulated) subscription WAS disabled. |
| `126-override-live-ngn-subscription-retry.json` | `POST /api/v1/platform/subscriptions/cc71b8e6-1f36-43b3-b98d-426cb2822dcb/billing-currency` | 200 | The same override again: Paystack now reports the subscription as non-renewing, which counts as already stopped, so the override completes (cancelled_subscription true). |
| `127-my-subscription-after-override.json` | `GET /api/v1/subscription/my-subscription` | 200 | After the override the tenant's billing_currency is the new one, but it is still locked to the paid period that was running. |

## How the app was run

A scratch Postgres database (`billing_capture`, migrated with `alembic upgrade head`; the script
then seeds the plan rows with the project's own `scripts/seed_data.create_subscription_plans`) and Redis
logical database 5 on a private port; uvicorn on 127.0.0.1:18766 started by hand with an
environment file of FAKE values (a throwaway Fernet `ENCRYPTION_KEY`, `ENVIRONMENT=test`,
`BILLING_PROVIDER_NGN=paystack`, `BILLING_PROVIDER_USD=flutterwave`, placeholder Flutterwave plan
ids and webhook hash). A second instance on 127.0.0.1:18767 had `BILLING_PROVIDER_USD` blank (USD
checkout off) for the `checkout_unavailable` captures. `PAYSTACK_BASE_URL` and
`FLUTTERWAVE_BASE_URL` pointed at the capture script's fake provider servers, so no real network
call was made. The per-IP HTTP rate-limit counters in the scratch Redis were cleared before every
call (signup alone allows 3 an hour); the 429 shape is not captured here. SMTP was not configured:
no e-mail left the machine.

## Simulated (everything a provider says)

Every provider answer in these captures comes from the script's fake Paystack / Flutterwave:
checkout links, hosted-payment results, transaction verification, subscription lists and cancels,
custom plan creation, and every provider webhook (`verif-hash` for Flutterwave, an HMAC with the
fake key for Paystack). The captures prove Luran's own request/response contract, not the
providers' real behaviour. Steps done through the project's code on the scratch database instead of
HTTP are named in each capture's `note` (first super admin, activating signed-up users, back-dating
or ending a paid period).

## Not exercised

- A real Paystack or Flutterwave sandbox round trip (see the frontend guide's verification table
  for the list of shapes that are still unverified there).
- `409 subscription_changed` (needs a concurrent change during a provider call).
- A real card-country flag from a real charge (the flag here comes from a simulated
  `charge.success` carrying `country_code: "US"`).
- The 429 rate-limit shape, e-mail delivery, and the browser.
