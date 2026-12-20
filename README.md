# CSV

`@oberon/csv` provides a pure Oberon-07z streaming reader and transactional writer. It needs no imports,
allocator or host services. A scanner or writer holds a fixed number of counters and flags. The caller provides scratch for one decoded field. No input chunk
or whole record needs to stay in memory.

## Reading

Import `CSV`, declare `scan: CSV.Scanner` and `field: CSV.Field`, and call
`CSV.Reset(scan, CSV.Comma, LEN(buf), 64)` once. After each read, set
`pos := 0` and `limit` to the number of bytes received. For example, a
client with a `Consume` procedure can drain a chunk this way.

```oberon
status := CSV.Next(scan, chunk, pos, limit, buf, field);
WHILE status = CSV.Ready DO
  Consume(buf, field.count, field.row, field.column, field.last);
  status := CSV.Next(scan, chunk, pos, limit, buf, field)
END
```

On `NeedInput`, refill the chunk and preserve the scratch prefix. At actual
EOF call `CSV.Finish(scan, field)`. If it returns `Ready`, consume that
field from the same scratch and call `Finish` once more for `End`. An empty
read alone does not imply EOF. On malformed data report the status and
`CSV.ErrorAt(scan)`. Earlier deliveries remain committed. A consumer needing
atomic rows should stage each row until `field.last`.

## Contract

- `Reset(VAR scan, separator, maxBytes, maxColumns)` returns BOOLEAN. Use a
  BYTE delimiter such as `CSV.Comma` (44) or `CSV.Tab` (9). A quote, CR,
  LF, negative decoded field limit or nonpositive row width limit returns
  FALSE with the previous scanner unchanged. A successful reset starts a
  new stream and clears diagnostics. A zero-byte budget permits empty fields.
- `Next(VAR scan, src, VAR pos, limit, VAR scratch, VAR field)` reads the
  byte interval [pos, limit) of src. The limit is exclusive. On return,
  pos indexes the first unconsumed byte. Only `Ready` publishes a field.
  `NeedInput` consumes the entire interval. Use distinct writable storage
  and keep src disjoint from scratch. The scanner never retains either.
- `Finish(VAR scan, VAR field)` signals EOF. It publishes at most one last
  field, including an empty one after a trailing separator. Repeated calls
  after the final field yield `End`. A terminating newline adds no phantom
  row. Empty input yields no rows. A blank line yields one empty field.
- `Field.row` and `column` start at one. `start` is the zero-based absolute
  stream byte offset, including the opening quote when present. `count` is
  the decoded byte count, with no terminator. `last` marks a row boundary.
  Only scratch[0, count) is valid after `Ready`. Copy out retained bytes
  before the next call. Assignment copies a field's metadata or a scanner's
  state by value. Independent scanner copies also need separate copies of
  unfinished scratch and input progress.
- `ErrorAt(scan)` returns the terminal failure's zero-based absolute byte
  position, or -1 when none exists. Stream offsets count only supplied
  intervals. Positions for missing input and counter exhaustion can be EOF.

The reader preserves payload bytes including whitespace, NUL and non-ASCII
data. It performs no UTF-8 validation, BOM removal, header interpretation
or column type conversion. Outside quotes the row endings are LF and CRLF.
Inside quotes every byte except the quote is payload, including CR and LF.
A doubled quote represents one quote. After a closing quote only another
quote, a separator, a row ending or EOF is legal. Each byte is examined once.

## Recovery

An invalid interval returns `InvalidRange`. A scratch buffer smaller than
the configured maximum returns `ShortBuffer`. Both preserve progress and
scratch. Retry with corrected arguments, preserving any unfinished prefix
when changing buffers. Use `Reset` after `InvalidState` (uninitialized
scanner or nonempty input after EOF).

The following errors are sticky until reset. They preserve the last field
metadata. Scratch may contain an unfinished prefix. The byte that proves
the failure is consumed, except that offset exhaustion stops before reading.

| Status | Error position |
|---|---|
| BadQuote | Quote in a plain field or unexpected byte after a closing quote |
| BadEnding | Bare CR outside a quoted field |
| Unterminated | EOF inside quotes |
| TooLong | First excess decoded byte, or second quote of an excess escaped quote |
| TooManyColumns | Separator that would start a column over the configured limit |
| Overflow | First byte beyond the signed 64-bit stream length limit |

## Writing

Import `W := CSV.Writer`. The writer retains an active flag, the delimiter, configured column limit and
row progress. It borrows input for the call and does not allocate. Append may
scan the field once to preflight and once to emit it.

```oberon
PROCEDURE Init*(VAR w: Writer; separator: BYTE; maxColumns: INTEGER): BOOLEAN;
PROCEDURE Append*(VAR w: Writer; src: ARRAY OF BYTE; start, count: INTEGER;
                  last: BOOLEAN; VAR dst: ARRAY OF BYTE; VAR used: INTEGER): INTEGER;
PROCEDURE Finish*(w: Writer): INTEGER;
```

`Init` rejects quote, CR, LF and nonpositive column limits without changing
existing state. `Append` consumes the source interval `[start, start+count)`
and appends at `dst[used]`. Use disjoint source and destination storage. It
emits a leading separator after the first field, quotes payload containing the
separator, quote, CR or LF, doubles each quote, and appends CRLF for a final
field. A row with one empty field is `CRLF`; the reader returns one empty
field for it. A final empty field after another field is retained.

The writer validates state, then source and destination ranges, then the column
limit, then output capacity. Results are `W.Ok`, `W.InvalidState`,
`W.InvalidRange`, `W.TooManyColumns` and `W.NoSpace`. A nonfinal field at the
maximum column is refused. On any refusal the writer, destination and `used`
are unchanged. On NoSpace, drain the existing prefix and set `used := 0`, or grow the
destination and preserve the existing prefix and `used`, then retry the same
field. The complete encoded field, separator and
row ending commit together. `Finish` returns `W.InvalidState` before Init,
`W.Incomplete` during an unfinished row, otherwise `W.Ok`; it does not close
the writer. After a completed row the writer can write another row.

## Consumer example

The package is MIT licensed and dependency-free. For a package available on
the public registry, create `gritpack.toml` in an empty directory:

```toml
[package]
name = "@oberon/csv-demo"
version = "0.1.0"
dialect = "oberon/07z"
encoding = "source/utf8"
files = ["src/**"]
```

Run `gritpack add @oberon/csv '=0.1.0'` and
`gritpack verify`. Save this as `src/Main.ob`:

```oberon
MODULE Main;
IMPORT CSV, W := CSV.Writer;

PROCEDURE main(): INTEGER;
VAR writer: W.Writer; scan: CSV.Scanner; field: CSV.Field;
    src: ARRAY 1 OF BYTE; small: ARRAY 4 OF BYTE; out: ARRAY 5 OF BYTE;
    scratch: ARRAY 1 OF BYTE; used, pos, status, result: INTEGER;
BEGIN
  result := 0; used := 0; src[0] := 97;
  IF ~W.Init(writer, CSV.Comma, 64) THEN result := 1
  ELSIF W.Append(writer, src, 0, 1, FALSE, small, used) # W.Ok THEN result := 2
  ELSE
    src[0] := 98;
    status := W.Append(writer, src, 0, 1, TRUE, small, used);
    IF (status # W.NoSpace) OR (used # 1) THEN result := 3
    ELSE
      out[0] := small[0];
      status := W.Append(writer, src, 0, 1, TRUE, out, used);
      IF (status # W.Ok) OR (W.Finish(writer) # W.Ok) OR (used # 5) THEN result := 4
      ELSIF ~CSV.Reset(scan, CSV.Comma, 1, 64) THEN result := 5
      ELSE
        pos := 0; status := CSV.Next(scan, out, pos, used, scratch, field);
        IF (status # CSV.Ready) OR (field.count # 1) OR field.last OR (scratch[0] # 97) THEN result := 6
        ELSE
          status := CSV.Next(scan, out, pos, used, scratch, field);
          IF (status # CSV.Ready) OR (field.count # 1) OR ~field.last OR (scratch[0] # 98) THEN result := 7
          ELSIF CSV.Finish(scan, field) # CSV.End THEN result := 8 END
        END
      END
    END
  END;
  RETURN result
END main;
END Main.
```

Build with `oberon build . -O --heap none -o demo` and run `./demo`. Success
is silent with exit zero. Keep the lock, restore it with `gritpack sync --frozen`, and run `gritpack verify`.

## Checking a source checkout

Use Bosun 0.1.9+build-650, Gritpack 1.2.91+build-1356, Linux coreutils,
awk, grep, sed and Oberon 1.0.0+build-371 on Linux x86-64. The compiler
SHA-256 is `1ad0fb64d32d69ad56d1055f87935aae6462aa99c4d7b04912b751e0f1f65c1f`.
Use a fresh absolute scratch directory for each invocation and one Victus
gate unit per command.

```sh
bosun list --json
bosun check
bosun test compiler="$(command -v oberon)" scratch="$(mktemp -d)" profile=debug
bosun mutate compiler="$(command -v oberon)" scratch="$(mktemp -d)" profile=debug fault=reader-quote
```

Repeat with `optimized` and `heap-free`. Mutations `reader-quote`,
`writer-space`, `writer-quote`, `writer-cr` and `writer-lf` must reach client
exits 41, 42, 43, 44 and 45 respectively between passing tests. A build failure is not detection. The
source archive retains the prior Python runner and its test inputs.

### Local staged hub

For a separately prepared local hub, append `--hub "$hub" --ca "$ca"` to
both `gritpack add` and `gritpack sync --frozen`. Set `hub` to the local hub
address and `ca` to its CA file. These local checks do not establish public
registry availability.

### Staged installation check

Run `bosun check` first to produce `.bosun/csv.capsule`. With a read-only
loopback hub serving the capsule and a CA file, choose an existing fresh
absolute scratch directory, absolute compiler and CA paths, and set `hub` to
`127.0.0.1:PORT`. Set `path` to a PATH containing Gritpack and system tools.
Run each as a separate Victus gate unit with the same arguments and scratch:

```sh
bosun install compiler="$compiler" scratch="$scratch" hub="$hub" ca="$ca" path="$PATH"
bosun restore compiler="$compiler" scratch="$scratch" hub="$hub" ca="$ca" path="$PATH"
```

Install creates a consumer and checks the README example. Restore copies its
lock into a separate fresh consumer and repeats the check with empty caches.
Both compare the capsule digest with the lock and installed files with the
checkout. Restore cannot reuse the scratch directory a second time. The hub is
prepared separately; these tasks do not publish.
