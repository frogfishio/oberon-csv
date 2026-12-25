# @oberon/csv

What is planned and not done. What the library does belongs in its README.

- Headers, column types and spreadsheet rules stay out of this package: they
  belong in layers on top of it.
- A writer that takes a field in pieces, if real records prove too large for
  their output buffer.

## Oberon Patterns

It follows the existing pattern for streaming readers: the caller owns the
buffers, and each call says whether it needs input, delivered an item or ended.
