# Spec: invoice webhooks

## Goal
Customers register an HTTPS endpoint and receive `invoice.created`, `invoice.updated` and `invoice.paid` events.

## Delivery
- Each event is stored in `webhook_events` before the first attempt.
- Eight workers take pending events from the queue in parallel. Each worker handles one event at a time.
- A delivery is a POST with a JSON body: `event_id`, `type`, `invoice`, `attempt`, `sent_at`.
- The endpoint has 10 seconds to answer. Any 2xx is success.
- Any 4xx answer is a permanent failure: the event is marked `failed` and is not retried.
- Network errors, timeouts and 5xx answers are retried. There are at most 6 attempts, waiting 1, 2, 4, 8 and 16 minutes between them.
- If an endpoint answers 429, we wait for the time in `Retry-After` and try again.

## Guarantees shown to customers
- Every event is either delivered or marked `failed` within 15 minutes of being created.
- Events for one invoice arrive in the order they happened, so customers can apply them one after another without checking.
- Delivery is at least once. To ignore duplicates, store the SHA-256 of the raw body and skip a body you have already seen.

## Security
- Each endpoint has a secret. We send `X-Signature`, the HMAC-SHA256 of the raw body.
- Secrets can be rotated. The old secret stays valid for 24 hours and we send one signature per valid secret.

## Acceptance criteria
- An endpoint that is down for 5 minutes receives all its events once it is back.
- A customer following the guarantees above ends up with the correct invoice state.
