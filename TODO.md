# @oberon/csv

What is planned and not done. What the library does belongs in its README.

- Headers, column types and spreadsheet rules stay out of this package: they
  belong in layers on top of it.
- Speed. Half of reading is making each field's STRING, which costs about
  475 ns a field in the standard library, and most of the rest is making a
  record and a cell per field in the region. A conversion from checked
  UTF-8 bytes to STRING in the language, and arrays in regions, would remove
  both; the reader would then run near its scan, which takes about 16 ms a
  megabyte.
- A layer under the records, for callers who want field bytes without
  making strings, if real callers ask for it.

## Oberon Patterns

The reader follows the pattern for streaming readers: the caller feeds
pieces, and each call says whether it delivered an item, needs input, ended
or failed. Records live in a region of the caller's, released all at once.
Buffers the library grows are Storage owners: the reader's are its own and
released by Close; the writer's output buffer is the caller's.
