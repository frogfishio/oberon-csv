# CSV for Oberon

Read and write CSV files of any size in memory that does not grow with the file:
about a hundred bytes, and a buffer of yours that holds the longest field. The
reader takes the file in whatever pieces it arrives, and hands back one field at
a time. The writer adds one whole field or changes nothing, so a full buffer is
emptied and tried again without losing or repeating a byte.

It follows [RFC 4180](https://www.rfc-editor.org/rfc/rfc4180), also accepts plain LF
row endings, and works with any one-byte separator, such as a tab. It deals in
bytes: it does not guess types, treat the first row as a header, or
check that text is UTF-8. It allocates no memory and needs no other package.

## Getting started

CSV is written entirely in Oberon and has no platform-specific dependencies.
The commands below use a Unix shell. Gritpack shows you the
[Oberon](https://oberonlang.org) compiler licence and asks you to accept it.

```sh
curl -fsSL https://get.gritpack.org/install/gritpack | sh
export PATH="$HOME/.frogfish/gritpack/bin:$PATH"
gritpack install oberon
oberon new table
cd table
gritpack add @oberon/csv '=1.0.0'
gritpack add @oberon/stdlib '=1.0.0'
```

Put this in `src/main.ob`. CSV itself does not need the standard library; the
example uses it for text and printing.

```oberon
MODULE Main;
(* Write a small table as CSV, then read it back field by field. *)
IMPORT CSV, W := CSV.Writer, IO, C := IO.Console, Text, Bytes;

VAR file: ARRAY 256 OF BYTE;   (* the CSV text *)
    size: INTEGER;             (* how much of it is used *)

PROCEDURE Add(VAR w: W.Writer; value: STRING; last: BOOLEAN);
VAR bytes: BYTES; cell: ARRAY 64 OF BYTE; i: INTEGER;
BEGIN
  bytes := Text.Encode(value);
  FOR i := 0 TO LEN(bytes) - 1 DO cell[i] := bytes[i] END;
  ASSERT(W.Append(w, cell, 0, LEN(bytes), last, file, size) = W.Ok)
END Add;

PROCEDURE Write;
VAR w: W.Writer;
BEGIN
  ASSERT(W.Reset(w, CSV.Comma, 2)); size := 0;
  Add(w, "name", FALSE);          Add(w, "quote", TRUE);
  Add(w, "Ada", FALSE);           Add(w, "It can do \"anything\"", TRUE);
  Add(w, "Hopper, Grace", FALSE); Add(w, "Ask forgiveness", TRUE);
  ASSERT(W.Finish(w) = W.Ok)
END Write;

PROCEDURE Read;
VAR scan: CSV.Scanner; field: CSV.Field; cell: ARRAY 64 OF BYTE;
    pos, status, at: INTEGER; used: Bytes.Range; value: STRING;
BEGIN
  ASSERT(CSV.Reset(scan, CSV.Comma, LEN(cell), 2)); pos := 0;
  status := CSV.Next(scan, file, pos, size, cell, field);
  WHILE status = CSV.Ready DO
    ASSERT(Bytes.Prefix(cell, field.count, used) & (Text.DecodeField(cell, used, value, at) = 0));
    ASSERT(C.PrintLine(Text.FromInt(field.row) + "." + Text.FromInt(field.column) + " " + value) = IO.Ok);
    status := CSV.Next(scan, file, pos, size, cell, field)
  END;
  ASSERT(CSV.Finish(scan, field) = CSV.End)
END Read;

PROCEDURE main(): INTEGER;
BEGIN
  Write; Read;
  RETURN 0
END main;
END Main.
```

`oberon run` prints each field after its row and column:

```text
1.1 name
1.2 quote
2.1 Ada
2.2 It can do "anything"
3.1 Hopper, Grace
3.2 Ask forgiveness
```

## Reading a file piece by piece

This program reads CSV of any size from standard input and writes it to standard
output. Give the writer `CSV.Tab` to turn commas into tabs.

```oberon
MODULE Main;
(* Copy CSV from standard input to standard output, one piece at a time. *)
IMPORT CSV, W := CSV.Writer, IO, C := IO.Console, Bytes, Text;

CONST Longest = 65536;                      (* the longest field we accept *)
VAR chunk: ARRAY 4096 OF BYTE;              (* a piece of the input *)
    cell: ARRAY Longest OF BYTE;            (* the field being read *)
    out: ARRAY 2 * Longest + 5 OF BYTE;     (* output not yet written *)
    used: INTEGER;                          (* how much of it there is *)

PROCEDURE Flush;
VAR part: Bytes.Range; sent: INTEGER;
BEGIN
  ASSERT(Bytes.Prefix(out, used, part));
  ASSERT(C.WriteAllRange(C.Stdout, out, part, sent) = IO.Ok);
  used := 0
END Flush;

PROCEDURE Copy(VAR w: W.Writer; field: CSV.Field);
BEGIN
  IF W.Append(w, cell, 0, field.count, field.last, out, used) = W.NoSpace THEN
    Flush;
    ASSERT(W.Append(w, cell, 0, field.count, field.last, out, used) = W.Ok)
  END
END Copy;

PROCEDURE main(): INTEGER;
VAR scan: CSV.Scanner; w: W.Writer; field: CSV.Field;
    pos, size, got, status, exit: INTEGER;
BEGIN
  ASSERT(CSV.Reset(scan, CSV.Comma, Longest, 1000) & W.Reset(w, CSV.Comma, 1000));
  used := 0; exit := 0;
  REPEAT
    got := C.ReadSome(chunk, 0, LEN(chunk), size);
    IF got = IO.Ok THEN
      pos := 0;
      status := CSV.Next(scan, chunk, pos, size, cell, field);
      WHILE status = CSV.Ready DO
        Copy(w, field);
        status := CSV.Next(scan, chunk, pos, size, cell, field)
      END
    ELSE
      ASSERT(got = IO.End);
      status := CSV.Finish(scan, field);
      IF status = CSV.Ready THEN Copy(w, field); status := CSV.Finish(scan, field) END
    END
  UNTIL status # CSV.NeedInput;
  Flush;
  IF status # CSV.End THEN
    ASSERT(C.ErrorLine("stopped at byte " + Text.FromInt(CSV.ErrorAt(scan))) = IO.Ok);
    exit := 1
  END;
  RETURN exit
END main;
END Main.
```

`Next` returns `Ready` for each field and `NeedInput` when it has used up the
piece. Read the next piece then, and leave `cell` alone: it may hold the first
part of a field. `Finish` gives the last field, if the file does not end with a
row ending, and then `End`. Any other status is an error: see
[what can go wrong](#what-can-go-wrong). The fields before it
were read correctly; to accept only whole rows, hold them back until `field.last`.

Three things that real files do:

- **Blank lines.** A blank line is a row of one empty field that is not quoted.
  To skip it, test
  `field.last & (field.column = 1) & (field.count = 0) & ~field.quoted`
  before you use the field.
- **Rows of different widths.** The width you pass to `Reset` is the most a row
  may have. A shorter row is accepted. To insist on a width, compare it with
  `field.column` when `field.last` is true.
- **A byte order mark.** Some Windows programs begin a file with the bytes
  EF BB BF. They are not part of the first field, and CSV steps over them,
  unless your separator is one of those three bytes.
  The writer adds none. Where a program needs one, put the three bytes at the
  start of `dst` yourself, and begin with `used := 3`.

## Reading

```oberon
PROCEDURE Reset*(VAR s: Scanner; separator: BYTE; maxBytes, maxColumns: INTEGER): BOOLEAN;
PROCEDURE Next*(VAR s: Scanner; src: ARRAY OF BYTE; VAR pos: INTEGER; limit: INTEGER;
                VAR scratch: ARRAY OF BYTE; VAR field: Field): INTEGER;
PROCEDURE Finish*(VAR s: Scanner; VAR field: Field): INTEGER;
PROCEDURE ErrorAt*(s: Scanner): INTEGER;
```

**`Reset`** starts a new file, whatever the scanner was doing. The separator is
any byte except a quote, CR or LF: `CSV.Comma` and `CSV.Tab` are named for you.
`maxBytes` is the longest field you accept, and `scratch` must hold that many
bytes; 0 accepts only empty fields. `maxColumns` is the widest row you accept, at
least 1; a large number costs nothing. Arguments it cannot use return FALSE and
leave the scanner as it was.

**`Next`** reads `src` from `pos` up to, but not including, `limit`, and leaves
`pos` at the first byte it has not used. `limit` is a position in `src`, not a
number of bytes. On `Ready`, `scratch` holds the field
from its first byte, without its quotes, until the next call. On `NeedInput`
every byte was used. `src` and `scratch` must be different arrays. The scanner
keeps no reference to either.

**`Finish`** says that the file has ended. It returns the last field if one is
still open, then `End`. A row ending at the end of the file does not start
another row. An empty file has no rows.

**`Field`** tells where a field was: `row` and `column`, from 1; `start`, the
position in the file of its first byte, counted from 0 and including an opening
quote; `count`, its length in `scratch`; `last`, whether it ends its row;
and `quoted`, whether it was in quotes, which tells `""` from nothing at all.

A quoted field may hold separators, row endings and doubled quotes, each pair of
which stands for one. Everything else is passed on as it is, spaces, zero bytes
and any encoding included.

You can copy a `Scanner` to come back to a place in the file. Copy `scratch` with
it, because it may hold the start of a field.

### What can go wrong

The file is damaged. `ErrorAt` gives the position of the byte that shows it:

| Status | What was found there |
|---|---|
| `BadQuote` | A quote inside a field that did not start with one, or something other than a separator, a row ending or a second quote after a closing quote |
| `BadEnding` | A CR without an LF after it, outside quotes |
| `Unterminated` | The opening quote of a field that is never closed |

The file goes past what you asked for. `ErrorAt` gives the position here too:

| Status | What was found there |
|---|---|
| `TooLong` | The first byte of a field beyond `maxBytes` |
| `TooManyColumns` | The separator before a column beyond `maxColumns` |

After any of these, every call returns the same status until `Reset`. To find
damage alone, choose a generous `maxBytes`, such as 1 MiB, and report `TooLong`
apart from the first table: such a field was not read to its end. The limit holds for every
column, also one you do not want.

The call was wrong. `ErrorAt` is -1:

| Status | What to do |
|---|---|
| `InvalidRange` | `pos` and `limit` do not lie within `src`. Nothing changed; call again with ones that do |
| `ShortBuffer` | `scratch` is shorter than `maxBytes`. Nothing changed; call again with a longer one that starts with the same bytes |
| `InvalidState` | There was no `Reset`, or more input came after `Finish`. Call `Reset` |

## Writing

```oberon
PROCEDURE Reset*(VAR w: Writer; separator: BYTE; maxColumns: INTEGER): BOOLEAN;
PROCEDURE Append*(VAR w: Writer; src: ARRAY OF BYTE; start, count: INTEGER;
                  last: BOOLEAN; VAR dst: ARRAY OF BYTE; VAR used: INTEGER): INTEGER;
PROCEDURE Finish*(w: Writer): INTEGER;
```

These are in `CSV.Writer`, imported above as `W`.

**`Reset`** starts a new file. It takes the same separators as the reader, and
the widest row you mean to write. Arguments it cannot use return FALSE and leave
the writer as it was.

**`Append`** adds one field, the `count` bytes of `src` from `start`, to `dst`
from `used`, and moves `used` past it. It writes the separator, then the field, and
ends the row with CR LF when `last` is true. It quotes a field that holds the
separator, a quote, CR or LF. It quotes two more, so that they survive: a field
that begins with a byte order mark, which readers drop from the start of a file,
and a row that is one empty field, because many programs skip a blank line.
`src` and `dst` must be different arrays.

**`Finish`** says whether the file can end here: `Ok`, or `Incomplete` in the
middle of a row.

When `Append` returns anything but `Ok`, it changed nothing:

| Status | What to do |
|---|---|
| `NoSpace` | Write out the first `used` bytes of `dst`, set `used := 0` and append the same field again |
| `TooManyColumns` | The row is full and this field is not its `last` |
| `InvalidRange` | `start` and `count` do not lie within `src`, or `used` within `dst` |
| `InvalidState` | There was no `Reset` |

A field must fit in `dst` whole. Twice its length plus 5 bytes is always enough.
If `Append` returns `NoSpace` when `used` is 0, `dst` is too short for that field,
and only a longer one will do.

A status that both modules name has the same value in both.

## What it costs

On an AMD Ryzen 5 8645HS, one core reads or writes over 100 MB a second of a
table whose fields are about 8 bytes long, in a program built with
`oberon run --release`. Without `--release` it is about a third of that. Each field
costs something too: a table of single digits is read at about half the speed,
and one of empty fields at about a quarter. So do quotes inside a field: text
full of them, such as JSON kept in a cell, is read at down to half the speed.
Memory does not grow with the file: the benchmarks, which hold a 1 MB table,
stay under 2 MB however much they process. They are in
[the repository](https://github.com/frogfishio/oberon-csv/tree/main/benchmarks).

To measure your own machine, set up [as for the tests](#running-the-tests) and
run this, which reads 500 MB and prints the speed:

```sh
oberon run --release --member benchmarks/read -- 500
```

`benchmarks/write` does the same for writing.

What you pass to `Reset` limits a field and a row. The arrays you pass limit a
field too: `scratch` when reading, `dst` when writing. The library sets
[no limit of its own](LIMITS.md).

## Running the tests

With Oberon installed as above:

```sh
git clone https://github.com/frogfishio/oberon-csv
cd oberon-csv
gritpack sync
oberon run --member tests
```

No output and exit status 0 mean that every test passed. A failure names the
line that failed.

## Learn more

- [oberonlang.org](https://oberonlang.org) teaches the language and has its reference.
- [gritpack.org](https://gritpack.org/install/) explains the package manager.

## Licence

[MIT](LICENSE). Copyright (c) 2026 Alexander R. Croft. Published by Frogfish LLC.
