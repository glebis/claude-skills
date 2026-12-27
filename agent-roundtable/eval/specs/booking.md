# Spec: group session booking

## Goal
Members book places in live online sessions. Members and hosts are in several countries.

## Data
- `sessions(id, host_id, starts_at, capacity, status)`. `starts_at` is the date and time the host typed, stored as text such as `2027-03-28 18:00`. No other time information is stored.
- `bookings(id, session_id, member_id, status, created_at)`. Status is `active` or `cancelled`.
- `credits(member_id, balance)`. One booking costs one credit.

## Booking
- On "Book", the server counts the session's active bookings. If the count is below capacity, it inserts a booking and takes one credit.
- Many members book in the first seconds after a session is published. A session never has more active bookings than its capacity.

## Cancelling
- A member can cancel up to 24 hours before the start and gets the credit back. After that the credit is lost.
- If the host cancels a session, every booking of that session, whatever its status, gets one credit back.

## Reminders
- Members get one reminder email exactly 24 hours before the start. It says: "Can't make it? Cancel now and get your credit back."
- The email shows the start time in the member's own time zone.

## Waiting list
- When a place frees up, it is offered to the first person on the waiting list, who has 12 hours to accept. If they don't, it goes to the next person.
- Places can free up until 1 hour before the start.

## Acceptance criteria
- A member in Lisbon and a member in Berlin both join at the right moment.
- No member ends up with more credits than they paid for.
- An offered place can always be used by the person who accepts it.
