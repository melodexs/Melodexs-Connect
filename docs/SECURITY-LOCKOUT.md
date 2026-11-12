# Login protection: IP rate limit + account lockout

Two layers protect `POST /api/login`. They answer different attacks, so both stay on.

| Layer | Keyed on | Limit | Stops |
|---|---|---|---|
| IP rate limit (`rate_limit.py`) | client address + path | 10 requests / 15 min | one address hammering the endpoint or trying many accounts |
| Account lockout (`account_lockout.py`) | HMAC of the lower-cased email | 5 wrong passwords / 15 min | many addresses attacking one account |

## What happens
1. IP limit is checked first (429 "Too many login attempts" when exceeded).
2. If the account is locked: **429** with the generic lockout message and a `Retry-After` header. The password is not even checked, so a locked account costs no bcrypt work and a correct guess does not get through.
3. Wrong password (or unknown email): the failure is counted. The 5th inside the window locks the account.
4. Correct password: the failure counter and any lock are cleared.

Lock length escalates by strike: **15 min, 1 hour, 24 hours** (stays at 24 hours). Strikes are forgotten after 7 days without a new lockout.

## Why it is built this way
* **Unknown emails are treated like real ones.** Otherwise lockout would reveal which addresses have accounts.
* **Same 401 message for wrong email and wrong password**, as before.
* **Email is hashed (HMAC with the session secret)** before it becomes a key, so raw addresses never sit in the rate table.
* **No migration.** State is three key families in the existing `api_rate_limits` table: `acct:fail:<h>`, `acct:lock:<h>` (the row's `window_start` is the unlock time) and `acct:strike:<h>`. Production's schema guard already knows that table.
* **Password reset lifts the lock** and wipes strikes: proving control of the inbox is stronger than the password.
* **`/api/forgot-password` and `/api/reset-password` are NOT locked per account.** A per-account lock there would let an attacker block a victim from recovering their account. Reset tokens are 256-bit; the IP limit covers abuse.

## Known limits
* A determined attacker can still keep a specific customer locked out by repeatedly failing their login (a lockout is a trade-off by nature). Mitigations: the lock is short at first, the customer can unlock themselves with "Forgot password", and the response never confirms the account exists.
* The 4-digit purchase PIN (`/api/purchase-pin/verify` and the PIN inside purchases) is still guarded only by the per-IP limit (20 / 15 min). It is a candidate for the same treatment.

## Support: unlocking a customer by hand
Ask them to use **Forgot password** (clears the lock). If that is not possible, an operator can delete that account's `acct:*` rows. Their keys are hashed, so compute the key with `account_lockout._keys(email)`.

## Purchase PIN lockout

A purchase PIN has four digits, so it can be guessed in at most 10,000 tries. The
per-IP limit does not stop someone who holds a stolen login and rotates addresses,
so the PIN has its own lockout, using the same engine as sign-in under a separate
key family (`pin:*`) so the two counters never mix.

| | |
|---|---|
| Trigger | 5 wrong PINs within 15 minutes |
| Lock | PIN entry only, for 15 minutes, then 1 hour, then 24 hours for repeat lockouts |
| While locked | the correct PIN is refused too (HTTP 429 with `Retry-After`) and nothing is debited |
| Still works | signing in, viewing the wallet and history |
| Cleared by | a correct PIN (the failure count), or a successful password reset (everything, strikes too) |

**One gate for every path.** Five endpoints verify a PIN: `/api/purchase-pin/verify`,
`/api/purchase-pin/change`, and the data, airtime and biller purchases. All call
`pin_lockout.check_pin`, so guessing through any of them locks all of them. A test
(`test_no_code_outside_the_gate_compares_a_pin_directly`) fails the build if any code
compares a PIN without going through it.

**Why failures are saved in a separate database session.** The purchase paths check the
PIN inside a transaction holding a `SELECT ... FOR UPDATE` lock on the wallet row.
Committing from that session would release the lock and commit half a purchase, and
raising afterwards would roll the counter back so the lock would never trigger. A short
second session saves the counter regardless. Verified against real PostgreSQL: while one
connection held the wallet-row lock for 8 seconds, the counter write finished in 0.26 s
with no blocking or deadlock.

### Unlocking a customer whose PIN is locked

* Easiest: they wait out the lock (the response says how long), or use **Forgot password**,
  which clears the PIN lock immediately.
* By hand, only on the customer's request: delete their `pin:*` rows from
  `api_rate_limits`. The keys are hashed, so find them by recomputing the digest for
  `user:<id>` with the app's session secret; there is no plain-text lookup by design.

