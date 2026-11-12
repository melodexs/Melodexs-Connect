# Operations

## Purchases that stay pending

A purchase is only marked successful when the supplier confirms it. Anything else
is held as `pending` rather than guessed, because a wrong "failed" would refund a
bundle the customer actually received.

1. `/api/status` is pinged every few minutes by the keep-alive workflow. Each ping
   schedules a sweep of ISQUAREDATA purchases pending longer than ten minutes
   (rate limited to one sweep every three minutes, 25 rows per batch).
2. A sweep requeries the supplier. A confirmed success finalises the transaction
   with the same effects as the webhook.
3. Still unknown stays pending. There are no automatic refunds.

## An airtime order WiseSub rejected

Symptom: a customer says airtime never arrived and the order sits `pending`
with the note `WiseSub returned HTTP 422 without a confirmed final outcome`.

1. Ask WiseSub about the order reference (`transaction_status`). A **404** means
   they never received it, so nothing was delivered. A good order answers 200
   with `status=delivered`.
2. If WiseSub has no record, refund the customer: set the transaction to
   `failed` only while it is still `pending` and credit the wallet in the same
   statement, so it cannot apply twice.
3. Do not retry on the customer's behalf; ask them to buy again.

Background: on Nov 10 2026 a 50 naira Glo order got HTTP 422 while 100 naira
orders worked on every network, so the app minimum is `MIN_AIRTIME_NAIRA`
(100) in `app/config.py`.

## A customer is locked out

Two separate locks exist and they do not affect each other:

* **Sign-in lock**: 5 wrong passwords on an account. Message `Too many failed
  sign-in attempts`. The customer can wait for the `Retry-After` time, or use
  Forgot password, which unlocks straight away.
* **Purchase PIN lock**: 5 wrong PINs. Sign-in and the wallet still work; only
  spending is paused. A password reset also clears it.

Support should never share or reset anything on the customer's behalf; point
them to Forgot password. Full design and limits: [SECURITY-LOCKOUT.md](SECURITY-LOCKOUT.md).

## Reconciling by hand

The admin page (`apps/web/admin.html`) opens with a **Needs attention** strip: pending
purchases, failed transactions among the latest 100, today's activity (Africa/Lagos
day) and customers with a N0 wallet. Pending is the one to clear first; the nav badge
shows the same count. Users and Transactions are searchable in the browser from the rows
already loaded, so a search makes no extra request. The Transactions list is the latest 100
across everyone; for one person's full history use the **View** button on their row in
Registered Users.

**Customer detail** (read-only) answers "my purchase did not arrive": balance, total topped
up, total spent (successful purchases only), pending and failed counts, and every
transaction newest first with its supplier and supplier reference. Unlike the customer's
own Wallet, it shows the full internal description (supplier rejections, reconciliation
notes). It has no refund or balance buttons by design; reconcile and resolve still go
through the endpoints below.

```
GET  /api/admin/purchases/pending          # what is stuck
POST /api/admin/purchases/reconcile        # requery a batch
POST /api/admin/purchases/{id}/resolve     # finalise as successful or failed
```

Resolving as failed refunds the wallet using the same conditional-update style as
the rest of the money path; it is safe to retry.

## Webhooks

`POST /api/webhooks/isquaredata` verifies `x-isquare-signature`, an HMAC-SHA512 of
the raw body keyed by the profile UUID. Unknown references are logged and ignored,
and replays never double-apply. If supplier callbacks never arrive, the sweep
above is what keeps purchases moving; setting the callback URL on the ISQUAREDATA
dashboard is a manual step.

## Catalogue synchronisation

```
POST /api/admin/data-plans/synchronize     # fetch, price, upsert
GET  /api/admin/data-plans/synchronization # last runs
```

Selling price is `ceil(cost * 1.02)`. Rows with a manual override keep it. Runs are
audited in `data_plan_sync_runs`.

## Monitoring

* `GET /api/status` is the health probe. It also touches the database, so a
  failing database surfaces here first.
* Keep-alive: `.github/workflows/keepalive.yml` pings the API every five minutes.
* Provider health: `POST /api/admin/providers/{slug}/health-check`.
