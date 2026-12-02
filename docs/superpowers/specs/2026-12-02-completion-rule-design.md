# Completion rule — design

Date: 2026-12-02
Status: approved and implemented (2026-12-02)
Touches: `orders/` (derived status), `chat/` (review prompt), `AGENTS.md`

## Intent

The SRS describes when a deal is complete twice, and the two descriptions
disagree. Section III (Direct Contact/Transaction, p.5) says acceptance is the
completion; section V (Buyer-Farmer Interaction Rules, p.8) says completion
needs both sides to review, with a seven-day fallback. A reviewer must not have
to choose between the code and the spec, so this file records which text
governs and why.

## What the SRS says

- p.5: "The system shall automatically mark a transaction as 'completed' when
  the farmer accepted an offer, prompting both sides to leave a review."
- p.5: "The system shall allow both Farmer and Buyer to mark a transaction as
  'completed' once the terms are agreed upon." — struck through.
- p.8: "A transaction will be marked as 'completed' when a seller accepted an
  offer and both sides left a review. A transaction with an accepted offer but
  no review will be marked as semi-completed if there's no action within seven
  days."

The struck line is gone by decision. The remaining two conflict on one point:
whether acceptance alone completes the deal.

## Decision

**The p.8 rule governs.** It is the later, more specific statement, it is the
one that mentions the semi-completed fallback, and it is the only one that
gives both parties' reviews a purpose. Reading p.5 as still live would make
the seven-day fallback unreachable and every review decorative.

What survives from p.5 is its second half: acceptance **prompts** both sides to
review. The offer panel already carries that prompt on both sides, and the
decision chat message names the agreed price, so the prompt has a place to
live without a second notification pipeline.

## What the code does

`Order.status` is derived, never stored (`orders/models.py`):

- `completed` once the buyer and the farmer each reviewed the accepted offer;
- `semi_completed` once seven days pass from acceptance with fewer than two
  reviews;
- `agreed` otherwise, which includes the moment of acceptance.

Acceptance records the deal and nothing more: no `completed` row is written,
no completion timestamp exists, and the status is computed when the row is
read. `SEMI_COMPLETED_AFTER` is the one constant that defines the fallback.

## Non-goals

- A manual "mark completed" button for either party.
- A stored completion state or a scheduled job that flips rows.
- Notifying both sides outside the offer panel and the decision message.

## Consequences

- The review form stays the only way to complete a deal.
- A late second review still promotes a semi-completed deal, so no background
  job can leave a finished deal stuck.
- `orders/tests.py` pins both halves: acceptance leaves the deal `agreed`, and
  both offer panels show the review prompt after acceptance.
