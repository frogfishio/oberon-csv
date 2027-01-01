# Changelog

## 0.2.0

A new interface: records of text in place of fields of bytes.

- The reader hands back whole records, in a region of yours, with each
  field's value as a STRING, and says where each record starts and how it
  ended. `ReadAll` reads a whole text at once.
- Every fault names its line, column, record and field, and `Describe`
  writes it for a person. A wrong field count or bytes that are not UTF-8
  skip the record; a fault of the grammar stops the reader.
- Fields must be UTF-8. A byte order mark at the start is data, as RFC 4180
  has it.
- `Rectangular` holds every record to the first one's field count; `Ragged`
  does not. The longest field and the widest row are no longer set: both
  grow as they need.
- The writer takes STRING fields and writes UTF-8 bytes into a buffer of
  yours, which it grows. `CopyRecord` copies a record read earlier with its
  own line end, so a text comes back byte for byte.
- It needs Oberon 1.3 and the standard library, and no longer builds without
  a heap.

## 0.1.0

- The first version: a streaming reader and an all-or-nothing writer.
