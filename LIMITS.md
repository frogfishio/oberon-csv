# Limits

This library holds nothing to a number of its own.

- A field, a record and a file can be any length. The reader keeps the bytes
  fed and not yet read, and one note for each field end in them; both grow
  as they need, and read bytes are moved out once they are as many as the
  unread ones.
- The records you keep are in your region, which holds what its limit
  allows. A field's text is held outside that limit, on the heap, until the
  region is reset or closed.
- The writer's output is your buffer, which it makes larger as a record
  needs.
- When memory is refused, the call says so (`Feed` returns FALSE; `Next`,
  `ReadAll` and the writer return `NoRoom`) and nothing moves.

Offsets, lines and record numbers are 64-bit integers, which at 100 MB a
second would last about 2,900 years.
