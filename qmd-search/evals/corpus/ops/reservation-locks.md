# Reservation locks

Prevent duplicate reservations by taking an atomic lock for the room and time slot before committing. Release the lock when the reservation expires or is cancelled.
