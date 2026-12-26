### Fixed

- APRS messages sent together each get their first try before any older one is retried. Retries
  used to take the whole two-a-minute limit, so the last of a batch could expire unsent.
- The packet page says "sent, no ack after 3 tries" or "never sent" with the reason, instead of
  "failed" for both.
