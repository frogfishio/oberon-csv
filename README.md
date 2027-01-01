# CSV for Oberon

Read and write CSV as records of text. The reader takes a file in whatever
pieces it arrives and hands back one whole record at a time: its fields as
strings, where it started, and how it ended. It says exactly what is wrong
with bad input and where: line, column, record and field. The writer turns
records into UTF-8 bytes, ready for a file or a socket, quoting only what
must be quoted, and adds a whole record or nothing.

It follows [RFC 4180](https://www.rfc-editor.org/rfc/rfc4180), also accepts
plain LF line ends, and takes any one-byte separator, such as a tab or a
semicolon. Every field must be UTF-8. It does not guess types or treat the
first record as a header: that belongs in a layer on top.

## Getting started

You need Oberon 1.3, which brings the regions and windows this library is
built on. The commands below use a Unix shell. [Oberon](https://oberonlang.org) comes
through the Gritpack package manager, which shows you its licence and asks
you to accept it.

```sh
curl -fsSL https://get.gritpack.org/install/gritpack | sh
export PATH="$HOME/.frogfish/gritpack/bin:$PATH"
gritpack install oberon
oberon new table
cd table
gritpack add @oberon/csv '=0.2.0'
gritpack add @oberon/stdlib '=1.0.0'
```

Put this in `src/main.ob`:

```oberon
(* SPDX-FileCopyrightText: Copyright (C) Alexander R. Croft *)
(* SPDX-License-Identifier: MIT *)
MODULE Main;
(* Write a small table as CSV, then read it back and print each record. *)
IMPORT CSV, W := CSV.Writer, Regions, Storage, Bytes, Text, IO, C := IO.Console;

PROCEDURE main*(): INTEGER;
VAR w: W.Writer; out: Storage.ByteBuffer; used, sent: INTEGER; e: CSV.Error;
    row: ARRAY 2 OF STRING; part: Bytes.Range;
    rows: Regions.Owner; records, rec: CSV.Record; status: INTEGER;

  PROCEDURE Add(name, quote: STRING);
  BEGIN
    row[0] := name; row[1] := quote;
    ASSERT(W.Record(w, row, out, used, e) = W.Ok)
  END Add;

BEGIN
  W.Init(w, ",", CSV.CrLf, CSV.Rectangular);
  out := NIL; used := 0;
  DEFER FREE(out);
  Add("name", "quote");
  Add("Ada", "It can do \"anything\"");
  Add("Hopper, Grace", "Ask forgiveness");
  part.start := 0; part.count := used;
  ASSERT(C.WriteAllRange(C.Stdout, out.data, part, sent) = IO.Ok);

  ASSERT(Regions.Open(rows, 65536));
  DEFER Regions.Close(rows);
  status := CSV.ReadAll(BYTES(WINDOW(out.data, 0, used)), ",", CSV.Rectangular, rows, records, e);
  IF status = CSV.Done THEN
    rec := records;
    WHILE rec # NIL DO
      ASSERT(C.PrintLine(Text.FromInt(rec.number) + ": " + CSV.Field(rec, 0)
        + " | " + CSV.Field(rec, 1)) = IO.Ok);
      rec := rec.next
    END
  ELSE
    ASSERT(C.ErrorLine(CSV.Describe(e)) = IO.Ok)
  END
  RETURN 0
END main;
END Main.
```

Run it with `oberon run`. It prints:

```text
name,quote
Ada,"It can do ""anything"""
"Hopper, Grace",Ask forgiveness
1: name | quote
2: Ada | It can do "anything"
3: Hopper, Grace | Ask forgiveness
```

Records live in a region of yours (`rows`). You decide how much memory it
may hold, and `Regions.Reset` gives it all back at once, so a program that
reads a large file resets after each batch and stays small. The written
bytes go into a buffer of yours (`out`), which the writer makes larger when
a record needs it; `used` says how many bytes it holds.

## Reading a file piece by piece

`ReadAll` suits text already in memory. For a file, a socket or standard
input, open a `CSV.Reader`, `Feed` it each piece, and call `Next` until it
says it needs more. This program copies CSV from standard input to standard
output, rewritten the way RFC 4180 writes it, and names the first problem
on standard error:

```oberon
(* SPDX-FileCopyrightText: Copyright (C) Alexander R. Croft *)
(* SPDX-License-Identifier: MIT *)
MODULE Main;
(* Copy CSV from standard input to standard output, record by record, the
   way RFC 4180 writes it: quoted only where needed, each record ended with
   CR LF. On bad input, say what and where on standard error and exit 1. *)
IMPORT CSV, W := CSV.Writer, Regions, Storage, Bytes, IO, C := IO.Console;

VAR chunk: ARRAY 4096 OF BYTE;

PROCEDURE main*(): INTEGER;
VAR r: CSV.Reader; w: W.Writer; out: Storage.ByteBuffer; rows: Regions.Owner;
    rec: CSV.Record; e: CSV.Error; part: Bytes.Range;
    got, n, used, sent, status, exit: INTEGER;
BEGIN
  CSV.Open(r, ",", CSV.Ragged);
  DEFER CSV.Close(r);
  W.Init(w, ",", CSV.CrLf, CSV.Ragged);
  out := NIL;
  DEFER FREE(out);
  ASSERT(Regions.Open(rows, 1000000));
  DEFER Regions.Close(rows);
  REPEAT
    got := C.ReadSome(chunk, 0, LEN(chunk), n);
    IF got = IO.Ok THEN ASSERT(CSV.Feed(r, WINDOW(chunk, 0, n))) ELSE CSV.End(r) END;
    used := 0;
    status := CSV.Next(r, rows, rec, e);
    WHILE status = CSV.Ready DO
      ASSERT(W.Rewrite(w, rec, out, used, e) = W.Ok);
      status := CSV.Next(r, rows, rec, e)
    END;
    part.start := 0; part.count := used;
    IF used > 0 THEN ASSERT(C.WriteAllRange(C.Stdout, out.data, part, sent) = IO.Ok) END;
    Regions.Reset(rows)
  UNTIL status # CSV.More;
  exit := 0;
  IF status = CSV.Failed THEN
    ASSERT(C.ErrorLine(CSV.Describe(e)) = IO.Ok); exit := 1
  END
  RETURN exit
END main;
END Main.
```

Given `id,name` and then `1,"open` on the next line, it prints `id,name`
and then, on standard error, `unclosed quote at line 2, column 3 (record 2,
field 2)`.

The pieces can be cut anywhere, inside a field, a quote or a CR LF: the
records are the same. The reader keeps only what it has been fed and not yet
handed back.

## Reading

`CSV.Open(r, separator, shape)` starts a reader. `shape` is `CSV.Rectangular`,
where every record must have as many fields as the first good one, or
`CSV.Ragged`, where any count goes. `CSV.Close(r)` gives back its memory;
`DEFER` it.

`CSV.Next(r, rows, rec, e)` returns:

| Status | Meaning |
|---|---|
| `CSV.Ready` | `rec` is the next record, made in `rows`. |
| `CSV.More` | Feed more input, or call `CSV.End`. |
| `CSV.Done` | After `End`: the input is used up. |
| `CSV.Failed` | `e` says what is wrong and where. |
| `CSV.NoRoom` | `rows` refused room. Nothing moved: call again with room. |

A record has `number` (from 1), `at` (its offset, line and column), `lineEnd`
(`CSV.CrLf`, `CSV.Lf`, or `CSV.NoLineEnd` for a last record without one),
`count`, and its fields from `first` through each cell's `next`. `CSV.Field(rec, i)`
gives field `i` from 0, `CSV.Matches(rec, i, s)` compares it, and
`CSV.FieldAt(rec, i, at)` gives where it starts.

A byte order mark at the start is part of the first field, as RFC 4180 has
it. A blank line is a record of one empty field.

### What can go wrong

| Kind | Example | Then |
|---|---|---|
| `UnclosedQuote` | `a,"b` at the end | stops |
| `QuoteInField` | `a,b"c` | stops |
| `TextAfterQuote` | `"a"b` | stops |
| `BareCarriageReturn` | a CR not followed by LF | stops |
| `NotUtf8` | a field's bytes are not UTF-8 | moves past the record |
| `FieldCount` | under `Rectangular`, another count than the first record's | moves past the record |

When a fault stops the reader, every later `Next` returns the same fault.
When it moves past, the next `Next` reads the record after. Where a record
has both kinds, the first in the text wins. `CSV.Describe(e)` writes it for a
person: `wrong field count at line 2, column 1 (record 2: 1 found, 2 expected)`.

`ReadAll` returns `Done` with every record, or the first fault, a
`FieldCount` included, with no records.

## Writing

`W.Init(w, separator, lineEnd, shape)` starts a writer. `W.Record(w, fields, out, used, e)`
writes one record as UTF-8 into `out` after its first `used` bytes, and adds
what it wrote to `used`. `out` is a `Storage.ByteBuffer`: start with `NIL`
and 0, send `out.data[0, used)` where it goes, set `used` back to 0, and
`FREE(out)` at the end. The writer replaces `out` with a larger one, holding
the same bytes, when a record does not fit.

A field is quoted when it holds the separator, a quote, a CR or an LF, and
quotes inside are doubled. A record that is one empty field is written
`""`, so it is not read back as a blank line. The result is `W.Ok`,
`W.Failed` (no fields, or under `Rectangular` another count than the first
record's), or `W.NoRoom` when a larger buffer was refused: then nothing was
written.

`W.Rewrite(w, rec, out, used, e)` writes a record read earlier, ended as the
writer ends records. `W.CopyRecord(w, rec, out, used, e)` ends it as it ended
in its input, so a file read and copied record by record under the same
separator comes back byte for byte where its quoting was already minimal.

## What it costs

On one core of an AMD Ryzen machine, a program built with
`oberon build --release` reads about 7 MB of ordinary CSV a second into
records, and writes about 24 MB a second. Memory does not grow with the
file: the benchmarks stay under 2 MB however much they process. The reader
holds the record it is reading and what was fed after it; the records you
keep are in your region, and its limit is yours. The library sets
[no limit of its own](LIMITS.md).

Half of reading is making each field's string. A program that only needs a
few columns of a wide file still pays for every field.

To measure your own machine, set up [as for the tests](#running-the-tests)
and run this, which reads 200 MB and prints how much it read; time it with
your shell:

```sh
oberon build --release --member benchmarks/read -o read.bin
time ./read.bin 200
```

`benchmarks/write` does the same for writing.

## Running the tests

With Oberon installed as above:

```sh
git clone https://github.com/frogfishio/oberon-csv
cd oberon-csv
gritpack sync
oberon run --member tests
```

It prints how many streams and tables agree, and exits 0. Their expected
values come from a model of the format in `tests/model/model.py`, which also
checks itself against RFC 4180's grammar and Python's `csv` module:
`python3 tests/model/model.py`. `python3 tests/model/emit.py` writes the
tests again from it.

## Learn more

- [oberonlang.org](https://oberonlang.org) teaches the language and has its reference.
- [gritpack.org](https://gritpack.org/install/) explains the package manager.

## Licence

[MIT](LICENSE). Copyright (c) 2026 Alexander R. Croft. Published by Frogfish LLC.
