#!/usr/bin/env python3
"""A model of CSV (the scanner, the per-record measure and fill, the
incremental reader with its queue of record ends, ReadAll and the
writer), checked against outside truth:

- RFC 4180 section 2's grammar, restated as a regular expression over
  whole texts, which must agree with the model on which texts read
  cleanly, over generated texts;
- RFC 4180 section 2's own examples (rules 1-7);
- Python's csv module (dialect excel, strict=True) as the oracle on
  generated tables: csv.writer's text equals the model writer's byte for
  byte (minimal quoting quotes exactly the fields this writer does, the
  lone empty field included), and csv.reader reads every text the model
  reads cleanly to the same fields (an empty line is Python's [] and our
  one empty field; Python takes a lone CR as a line end, which we refuse,
  so texts holding one are compared on the fault side only);
- split-piece fuzzing: every text fed in every two-piece split, and one
  byte at a time, gives the same records and faults as fed whole;
- the round-trip properties over generated xorshift tables;
- the acceptance tables of the library's contract.

The library's generated tests (tests/src/Streams.ob, tests/src/Tables.ob)
take every expected value from this model; tests/model/emit.py writes
them. `--emit EXPR` prints what the model gives for one expression.
Run: python3 tests/model/model.py [--emit EXPR]
"""
import csv, io, pathlib, random, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

# --- Locations ------------------------------------------------------------------

def locate(text: str, origin, offset):
    """The location of byte `offset` of `text` (well-formed), read from
    `origin`, which starts a line (column 1)."""
    o, l, c = origin
    prefix = text.encode("utf-8")[:offset].decode("utf-8")
    for ch in prefix:
        o += len(ch.encode("utf-8"))
        if ch == "\n":
            l, c = l + 1, 1
        else:
            c += 1
    return (o, l, c)

# --- Faults ------------------------------------------------------------------

class Fault(Exception):
    """A CsvError: kind and its payload, as the tests state it.
    Place faults: (location, record, field). FieldCount: (location or None,
    record, expected, found). NoFields: None."""
    def __init__(self, kind, where=None):
        super().__init__(kind, where)
        self.kind, self.where = kind, where
    def __eq__(self, other):
        return isinstance(other, Fault) and (self.kind, self.where) == (other.kind, other.where)
    def __hash__(self):
        return hash((self.kind, self.where))
    def __repr__(self):
        return f"Fault({self.kind!r}, {self.where!r})"

SYNTAX = {"UnclosedQuote", "QuoteInField", "TextAfterQuote", "BareCarriageReturn"}

# --- The scanner -----------------------------------------------------------------
# Units: Quote, Separator, Cr, Lf, Other. States: RecordStart, FieldStart,
# Unquoted, Quoted, QuoteSeen, CrSeen. step returns (state, event); events:
# Pending, Content, FieldEnd, ("RecordEnd", "CrLf"|"Lf"), ("Fault", problem).

def unit(b, sep):
    if b == 0x22: return "Quote"
    if b == sep: return "Separator"
    if b == 0x0D: return "Cr"
    if b == 0x0A: return "Lf"
    return "Other"

def step(state, u):
    if state in ("RecordStart", "FieldStart"):
        return {"Quote": ("Quoted", "Pending"), "Separator": ("FieldStart", "FieldEnd"),
                "Cr": ("CrSeen", "Pending"), "Lf": ("RecordStart", ("RecordEnd", "Lf")),
                "Other": ("Unquoted", "Content")}[u]
    if state == "Unquoted":
        return {"Quote": (state, ("Fault", "QuoteInField")), "Separator": ("FieldStart", "FieldEnd"),
                "Cr": ("CrSeen", "Pending"), "Lf": ("RecordStart", ("RecordEnd", "Lf")),
                "Other": ("Unquoted", "Content")}[u]
    if state == "Quoted":
        return ("QuoteSeen", "Pending") if u == "Quote" else ("Quoted", "Content")
    if state == "QuoteSeen":
        return {"Quote": ("Quoted", "Content"), "Separator": ("FieldStart", "FieldEnd"),
                "Cr": ("CrSeen", "Pending"), "Lf": ("RecordStart", ("RecordEnd", "Lf")),
                "Other": (state, ("Fault", "TextAfterQuote"))}[u]
    if state == "CrSeen":
        return ("RecordStart", ("RecordEnd", "CrLf")) if u == "Lf" else (state, ("Fault", "BareCarriageReturn"))
    raise AssertionError(state)

def finish(state):
    """At the end of the input: NoRecord, Ended, or a problem."""
    return {"RecordStart": "NoRecord", "FieldStart": "Ended", "Unquoted": "Ended", "QuoteSeen": "Ended",
            "Quoted": "UnclosedQuote", "CrSeen": "BareCarriageReturn"}[state]

# --- One record ------------------------------------------------------------------

def measure(data: bytes, sep):
    """The byte pass: (fields, text bytes, lines, broken) where broken is
    (problem, position, field) or None. `data` is one whole record."""
    state, fields, text, start, field = "RecordStart", 0, 0, 0, 1
    lines = data.count(b"\n")
    for i, b in enumerate(data):
        state, ev = step(state, unit(b, sep))
        if ev == "Content":
            text += 1
        elif ev == "FieldEnd":
            fields += 1; field += 1; start = i + 1
        elif ev[0] == "RecordEnd":
            assert i == len(data) - 1
            return fields + 1, text, lines, None
        elif ev[0] == "Fault":
            assert i == len(data) - 1
            pos = i - 1 if ev[1] == "BareCarriageReturn" else i
            return fields, text, lines, (ev[1], pos, field)
    end = finish(state)
    if end == "NoRecord":
        raise AssertionError("an empty record")
    if end == "Ended":
        return fields + 1, text, lines, None
    pos = start if end == "UnclosedQuote" else len(data) - 1
    return fields, text, lines, (end, pos, field)

def fieldNumberAt(data: bytes, position, sep):
    state, field = "RecordStart", 1
    for b in data[:position]:
        state, ev = step(state, unit(b, sep))
        if ev == "FieldEnd":
            field += 1
    return field

def utf8Error(data: bytes):
    """The UTF-8 check: the offset of the first wrong sequence, or None."""
    try:
        data.decode("utf-8")
        return None
    except UnicodeDecodeError as e:
        return e.start

def notUtf8(data, bad, origin, number, field):
    prefix = data[:bad].decode("utf-8")
    return Fault("NotUtf8", (locate(prefix, origin, bad), number, field))

def readRecord(data: bytes, origin, number, sep, expected, sizes=None):
    """Reading one record: a record or a Fault. A record that breaks the grammar:
    NotUtf8 before the break, else the grammar's fault. A whole record: a
    FieldCount (at its start), then fill, which meets NotUtf8 in a content
    run."""
    fields, text, lines, broken = sizes or measure(data, sep)
    if broken:
        bad = utf8Error(data[:broken[1]])
        if bad is not None:
            return notUtf8(data, bad, origin, number, fieldNumberAt(data, bad, sep))
        return Fault(broken[0], (locate(data[:broken[1]].decode("utf-8"), origin, broken[1]), number, broken[2]))
    if expected is not None and expected != fields:
        return Fault("FieldCount", (origin, number, expected, fields))
    return fill(data, origin, number, sep, fields, text)

def fill(data: bytes, origin, number, sep, fields, size):
    """Runs the scanner over the bytes, appending each run of content bytes
    (checked as UTF-8 as it goes) and one bound per field: (end, quoted)."""
    state, text, bounds, lineEnd = "RecordStart", bytearray(), [], None
    run, quoted, field = None, False, 1
    def flush(i):
        nonlocal run
        if run is not None:
            bad = utf8Error(data[run:i])
            if bad is not None:
                return run + bad
            text.extend(data[run:i]); run = None
        return None
    for i, b in enumerate(data):
        starting = state in ("RecordStart", "FieldStart")
        u = unit(b, sep)
        state, ev = step(state, u)
        if starting and u == "Quote":
            quoted = True
        if ev == "Content":
            if run is None:
                run = i
            continue
        bad = flush(i)
        if bad is not None:
            return notUtf8(data, bad, origin, number, field)
        if ev == "FieldEnd":
            bounds.append((len(text), quoted)); quoted = False; field += 1
        elif ev != "Pending" and ev[0] == "RecordEnd":
            bounds.append((len(text), quoted)); lineEnd = ev[1]
        elif ev != "Pending":
            raise AssertionError("fill met a fault")
    if lineEnd is None:
        bad = flush(len(data))
        if bad is not None:
            return notUtf8(data, bad, origin, number, field)
        assert finish(state) == "Ended"
        bounds.append((len(text), quoted))
    assert len(bounds) == fields and len(text) == size, "measure and fill disagree"
    out, start = [], 0
    for end, _ in bounds:
        out.append(bytes(text[start:end]).decode("utf-8")); start = end
    return Record(tuple(out), number, origin, lineEnd, tuple(bounds), sep)

def fieldAtOnDemand(record, index):
    """FieldAt: walks the record from its start, as written: each
    field's quotes when it was quoted, its content with `"` doubled when
    quoted, the separator between fields."""
    at, sep = record.at, chr(record.sep)
    def after(loc, ch):
        return locate(ch, loc, len(ch.encode("utf-8")))
    for i, (field, (_, quoted)) in enumerate(zip(record.fields, record.bounds)):
        if i == index:
            return at
        if quoted:
            at = after(at, '"')
        for ch in field:
            at = after(at, ch)
            if quoted and ch == '"':
                at = after(at, ch)
        if quoted:
            at = after(at, '"')
        at = after(at, sep)
    raise IndexError(index)

class Record:
    def __init__(self, fields, number, at, lineEnd, bounds, sep):
        self.fields, self.number, self.at, self.lineEnd, self.bounds, self.sep = fields, number, at, lineEnd, bounds, sep
        self.ats = tuple(fieldAtOnDemand(self, i) for i in range(len(fields)))
    def __eq__(self, other):
        return isinstance(other, Record) and vars(self) == vars(other)
    def __repr__(self):
        return f"Record({self.fields!r}, {self.number}, {self.at}, {self.lineEnd!r})"

# --- The reader ------------------------------------------------------------------

class Reader:
    def __init__(self, sep=0x2C, shape="Rectangular"):
        self.sep, self.shape = sep, shape
        self.pending, self.head = bytearray(), 0
        self.at, self.number, self.expected = (0, 1, 1), 0, None
        self.state = "RecordStart"
        self.endings, self.taken = [], 0      # each the end of a record
        self.ended, self.broken, self.stopped = False, False, None

    def feed(self, piece: bytes):
        assert not self.ended
        if self.broken:
            return
        # The counting pass and the storing pass share the scanner.
        trial, count = self.state, 0
        for b in piece:
            trial, ev = step(trial, unit(b, self.sep))
            if ev not in ("Pending", "Content", "FieldEnd"):
                count += 1
                if ev[0] == "Fault":
                    break
        for b in piece:
            self.pending.append(b)
            self.state, ev = step(self.state, unit(b, self.sep))
            if ev in ("Pending", "Content", "FieldEnd"):
                continue
            self.endings.append(len(self.pending))
            count -= 1
            if ev[0] == "Fault":
                self.broken = True
                break
        assert count == 0

    def end(self):
        self.ended = True

    def next(self):
        """A Record, None (feed more / used up), or a Fault."""
        if self.stopped:
            return self.stopped
        queued = self.taken < len(self.endings)
        if queued:
            end = self.endings[self.taken]
            # Only the last end can be where the grammar broke: feed keeps
            # nothing after it.
            broken = self.broken and self.taken == len(self.endings) - 1
        elif not self.ended or self.head == len(self.pending):
            return None
        else:
            end = len(self.pending)
            broken = finish(self.state) not in ("Ended", "NoRecord")
        data = bytes(self.pending[self.head:end])
        number = self.number + 1
        expected = self.expected if self.shape == "Rectangular" else None
        sizes = measure(data, self.sep)
        out = readRecord(data, self.at, number, self.sep, expected, sizes)
        self.at = (self.at[0] + len(data), self.at[1] + sizes[2], 1)
        self.head = end
        self.number = number
        if queued:
            self.taken += 1
        if isinstance(out, Fault):
            if out.kind in SYNTAX or broken:
                self.stopped = out
        elif self.expected is None:
            self.expected = len(out.fields)
        return out

def drain(reader, outs):
    """Takes every outcome `next` has now. A stopped reader repeats its
    fault on every call; it is taken once, and checked to repeat."""
    while True:
        if reader.stopped is not None and outs and outs[-1] is reader.stopped:
            assert reader.next() == reader.stopped
            return
        o = reader.next()
        if o is None:
            return
        outs.append(o)

def feedAll(pieces, sep=0x2C, shape="Rectangular"):
    reader, outs = Reader(sep, shape), []
    for p in pieces:
        reader.feed(p)
        drain(reader, outs)
    reader.end()
    drain(reader, outs)
    return outs

def readAll(data: bytes, sep=0x2C, shape="Rectangular"):
    """ReadAll over a whole text: the records, or the first fault."""
    origin, number, expected, out = (0, 1, 1), 0, None, []
    state, start, lines = "RecordStart", 0, 0
    i = 0
    bounds = []
    for i, b in enumerate(data):
        if b == 0x0A:
            lines += 1
        state, ev = step(state, unit(b, sep))
        if ev in ("Pending", "Content", "FieldEnd"):
            continue
        bounds.append((start, i + 1, lines)); start, lines = i + 1, 0
        if ev[0] == "Fault":
            break
    else:
        if start < len(data):
            bounds.append((start, len(data), lines))
    for s, e, ls in bounds:
        number += 1
        o = readRecord(data[s:e], origin, number, sep, expected if shape == "Rectangular" else None)
        if isinstance(o, Fault):
            return o
        if expected is None:
            expected = len(o.fields)
        out.append(o)
        origin = (origin[0] + e - s, origin[1] + ls, 1)
    return out

# --- The writer ------------------------------------------------------------------

class Writer:
    def __init__(self, sep=",", lineEnd="CrLf", shape="Rectangular"):
        self.sep, self.lineEnd, self.shape = sep, lineEnd, shape
        self.expected, self.written = None, 0
    def quoted(self, field, alone):
        return any(c in field for c in (self.sep, '"', "\r", "\n")) or (alone and field == "")
    def record(self, fields, into: list, lineEnd="dialect"):
        """Record; with a lineEnd ("CrLf", "Lf" or None), CopyRecord,
        which ends the record as the record it copies ended."""
        if lineEnd == "dialect":
            lineEnd = self.lineEnd
        if not fields:
            return Fault("NoFields")
        if self.shape == "Rectangular" and self.expected is not None and len(fields) != self.expected:
            return Fault("FieldCount", (None, self.written + 1, self.expected, len(fields)))
        parts = []
        for f in fields:
            parts.append('"' + f.replace('"', '""') + '"' if self.quoted(f, len(fields) == 1) else f)
        into.append(self.sep.join(parts) + {"CrLf": "\r\n", "Lf": "\n", None: ""}[lineEnd])
        if self.expected is None:
            self.expected = len(fields)
        self.written += 1
        return None

def copy(records, sep=",", lineEnd="CrLf", shape="Ragged"):
    """CopyRecord over read records (Record objects)."""
    w, out = Writer(sep, lineEnd, shape), []
    for r in records:
        f = w.record(list(r.fields), out, r.lineEnd)
        if f:
            return f
    return "".join(out)

def copied(fields, sep, lineEnd):
    """The text CopyRecord writes for one record."""
    out = []
    Writer(sep, "CrLf", "Ragged").record(list(fields), out, lineEnd)
    return "".join(out)

def write(records, sep=",", lineEnd="CrLf", shape="Ragged"):
    w, out = Writer(sep, lineEnd, shape), []
    for r in records:
        f = w.record(list(r), out)
        if f:
            return f
    return "".join(out)

# --- Shorthands the tests' `// model:` lines use -------------------------------------

def rows(data, sep=",", shape="Rectangular", pieces=None):
    """The outcomes of feeding `data` (bytes or str) whole: each record's
    fields as a tuple, each fault as itself."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    outs = feedAll([data] if pieces is None else pieces, ord(sep), shape)
    return [o.fields if isinstance(o, Record) else o for o in outs]

def where(data: bytes, offset):
    """The independent location oracle over the whole input: line = 1 +
    the LFs before the offset; column = 1 + the runes since the last LF
    (those bytes are UTF-8 whenever a location is reported there)."""
    last = data.rfind(b"\n", 0, offset)
    return (offset, data.count(b"\n", 0, offset) + 1, len(data[last + 1:offset].decode("utf-8")) + 1)

def oracle(data, outs):
    for o in outs:
        if isinstance(o, Record):
            assert o.at == where(data, o.at[0]), (data, o)
            for a in o.ats:
                assert a == where(data, a[0]), (data, o, a)
        elif o.kind != "NoFields":
            at = o.where[0]
            assert at == where(data, at[0]), (data, o)

def every(data, sep=",", shape="Rectangular"):
    """rows() fed whole, if every two-piece split and the one-byte feed
    agree with it; an AssertionError otherwise."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    whole = feedAll([data], ord(sep), shape)
    oracle(data, whole)
    for cut in range(len(data) + 1):
        assert feedAll([data[:cut], data[cut:]], ord(sep), shape) == whole, (data, cut)
    assert feedAll([data[i:i + 1] for i in range(len(data))], ord(sep), shape) == whole, data
    return [o.fields if isinstance(o, Record) else o for o in whole]

def records(data, sep=",", shape="Rectangular"):
    """The full records of feeding `data` whole: (fields, number, at, lineEnd, fieldAts)."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    return [(o.fields, o.number, o.at, o.lineEnd, o.ats) if isinstance(o, Record) else o
            for o in feedAll([data], ord(sep), shape)]

def whole(data, sep=",", shape="Rectangular"):
    if isinstance(data, str):
        data = data.encode("utf-8")
    o = readAll(data, ord(sep), shape)
    return o if isinstance(o, Fault) else [r.fields for r in o]

# --- The round-trip generator ----------------------------------------------------

ALPHABET = ["", "a", ",", '"', "\r", "\n", "\r\n", " ", "\t", "é"]
MASK = (1 << 64) - 1

class XorShift:
    def __init__(self, seed):
        self.x = seed
    def next(self):
        x = self.x
        x ^= (x << 13) & MASK
        x ^= x >> 7
        x ^= (x << 17) & MASK
        self.x = x
        return x

def tables(seed=0x9E3779B97F4A7C15, count=48):
    g = XorShift(seed)
    out = []
    for t in range(count):
        sep = "," if t % 2 == 0 else "\t"
        lineEnd = "CrLf" if (t // 2) % 2 == 0 else "Lf"
        n = g.next() % 21
        recs = []
        for _ in range(n):
            k = 1 + g.next() % 5
            recs.append(tuple(ALPHABET[g.next() % 10] for _ in range(k)))
        out.append((sep, lineEnd, recs))
    return out

# --- Checks ----------------------------------------------------------------------

def check_todo():
    """The contract's acceptance tables."""
    CRLF = "\r\n"
    assert write([("name", "quote"), ("Ada", 'It can do "anything"'), ("Hopper, Grace", "Ask forgiveness")], shape="Rectangular") == \
        'name,quote\r\nAda,"It can do ""anything"""\r\n"Hopper, Grace",Ask forgiveness\r\n'
    assert write([("Hopper, Grace", 'It can do "anything"')]) == '"Hopper, Grace","It can do ""anything"""\r\n'
    assert write([("a\nb", "c\r\nd")]) == '"a\nb","c\r\nd"\r\n'
    assert write([("",)]) == '""\r\n'
    assert write([("", "")]) == ",\r\n"
    assert write([(" a ",)]) == " a \r\n"
    assert write([('"',)]) == '""""\r\n'
    assert write([("é,x",)]) == '"é,x"\r\n'
    assert write([]) == ""
    assert write([()]) == Fault("NoFields")
    assert write([("a", "b"), ("c",)], shape="Rectangular") == Fault("FieldCount", (None, 2, 2, 1))
    assert write([("a", "b")], sep="\t", lineEnd="Lf") == "a\tb\n"
    # Reading.
    assert every("a,b\nc,d") == [("a", "b"), ("c", "d")]
    assert every("a,b" + CRLF) == [("a", "b")]
    assert every("a\r\n\r\nb\r\n", shape="Ragged") == [("a",), ("",), ("b",)]
    assert every('"x\r\ny",z') == [("x\r\ny", "z")]
    assert every('"a""b",c\r\n') == [('a"b', "c")]
    assert every("a,b\r\nc,d") == [("a", "b"), ("c", "d")]
    assert every("a\tb", sep="\t") == [("a", "b")]
    assert every("a\tb") == [("a\tb",)]
    assert every("\ufeffa") == [("\ufeffa",)]
    assert every("") == []
    assert every('a,"b') == [Fault("UnclosedQuote", ((2, 1, 3), 1, 2))]
    assert every('a,b"c') == [Fault("QuoteInField", ((3, 1, 4), 1, 2))]
    assert every('"a"b') == [Fault("TextAfterQuote", ((3, 1, 4), 1, 1))]
    assert every("a\rb") == [Fault("BareCarriageReturn", ((1, 1, 2), 1, 1))]
    assert every("a,b\r\nc\r\nd,e\r\n") == [("a", "b"), Fault("FieldCount", ((5, 2, 1), 2, 2, 1)), ("d", "e")]
    assert every('"x\r\ny",z\r\né,"w') == [("x\r\ny", "z"), Fault("UnclosedQuote", ((13, 3, 3), 2, 2))]
    # readAll fails at the first fault.
    assert whole("a,b\r\nc\r\nd,e\r\n") == Fault("FieldCount", ((5, 2, 1), 2, 2, 1))
    print("contract tables: hold")

def check_rfc():
    """RFC 4180 section 2, rules 1-7, with their own examples."""
    assert every("aaa,bbb,ccc\r\nzzz,yyy,xxx\r\n") == [("aaa", "bbb", "ccc"), ("zzz", "yyy", "xxx")]   # 1
    assert every("aaa,bbb,ccc\r\nzzz,yyy,xxx") == [("aaa", "bbb", "ccc"), ("zzz", "yyy", "xxx")]       # 2
    assert every("field_name,field_name,field_name\r\naaa,bbb,ccc\r\nzzz,yyy,xxx\r\n") == \
        [("field_name",) * 3, ("aaa", "bbb", "ccc"), ("zzz", "yyy", "xxx")]                          # 3
    assert every("aaa,bbb,ccc") == [("aaa", "bbb", "ccc")]                                            # 4
    assert every('"aaa","bbb","ccc"\r\nzzz,yyy,xxx') == [("aaa", "bbb", "ccc"), ("zzz", "yyy", "xxx")] # 5
    assert every('"aaa","b\r\nbb","ccc"\r\nzzz,yyy,xxx') == [("aaa", "b\r\nbb", "ccc"), ("zzz", "yyy", "xxx")]  # 6
    assert every('"aaa","b""bb","ccc"') == [("aaa", 'b"bb', "ccc")]                                  # 7
    # The grammar as a regular expression over a whole text (CRLF; any
    # non-structural rune as TEXTDATA, as this reader is UTF-8, not ASCII).
    textdata = r'[^",\r\n]'
    escaped = r'"(?:[^"]|"")*"'
    field = f"(?:{escaped}|{textdata}*)"
    record = f"{field}(?:,{field})*"
    grammar = re.compile(f"(?:{record})(?:\r\n{record})*(?:\r\n)?", re.S)
    rng = random.Random(4180)
    agree = 0
    for _ in range(40000):
        text = "".join(rng.choice(['a', ',', '"', '\r\n', '\r', '\n', 'é', ' ']) for _ in range(rng.randrange(0, 9)))
        if "\n" in text.replace("\r\n", ""):
            continue      # LF alone: ours accepts it (the brief), RFC 4180 doesn't
        if text == "":
            continue      # RFC 4180's file has one record at least; ours reads no records
        ok = not isinstance(whole(text, shape="Ragged"), Fault)
        assert ok == bool(grammar.fullmatch(text)), repr(text)
        agree += 1
    print(f"RFC 4180: rules 1-7 hold; grammar agrees on {agree} generated texts")

def py_read(text):
    rd = csv.reader(io.StringIO(text, newline=""), dialect="excel", strict=True)
    return [tuple(r) if r else ("",) for r in rd]

def py_write(recs, sep, lineEnd):
    out = io.StringIO(newline="")
    w = csv.writer(out, dialect="excel", delimiter=sep, lineterminator="\r\n" if lineEnd == "CrLf" else "\n")
    for r in recs:
        w.writerow(r)
    return out.getvalue()

def check_python():
    rng = random.Random(10)
    alphabet = ["", "a", ",", '"', "\r", "\n", "\r\n", " ", "\t", "é", "b c", '""', "😀"]
    tables_ = 0
    for _ in range(3000):
        sep = rng.choice([",", "\t", ";"])
        lineEnd = rng.choice(["CrLf", "Lf"])
        recs = [tuple(rng.choice(alphabet) for _ in range(rng.randrange(1, 6))) for _ in range(rng.randrange(0, 12))]
        mine = write(recs, sep, lineEnd)
        assert mine == py_write(recs, sep, lineEnd), (recs, mine)
        assert whole(mine, sep, "Ragged") == list(recs)
        assert py_read_sep(mine, sep) == list(recs)
        tables_ += 1
    # Texts: where ours reads cleanly, Python's strict reader agrees.
    clean = faults = compared = 0
    for _ in range(60000):
        text = "".join(rng.choice(['a', ',', '"', '\r\n', '\n', '\r', 'é', ' ', '""']) for _ in range(rng.randrange(0, 10)))
        mine = whole(text, ",", "Ragged")
        try:
            theirs = py_read(text)
        except csv.Error:
            theirs = None
        if isinstance(mine, Fault):
            faults += 1
            # Python's strict mode refuses text after a closing quote and
            # an unclosed quote, as we do. It keeps a quote inside an
            # unquoted field as data (RFC 4180 rule 5 forbids it; we
            # refuse it) and takes a lone CR as a line end (we refuse
            # it), so those faults have no counterpart to compare.
            if mine.kind in ("TextAfterQuote", "UnclosedQuote") and "\r" not in text.replace("\r\n", ""):
                assert theirs is None, (text, mine, theirs)
                compared += 1
        else:
            clean += 1
            assert theirs == mine, (text, mine, theirs)
    print(f"Python csv: {tables_} tables written byte-identically and read back; {clean} clean texts agree; {faults} faulted, {compared} of them refused by Python's strict mode too")

def py_read_sep(text, sep):
    rd = csv.reader(io.StringIO(text, newline=""), dialect="excel", delimiter=sep, strict=True)
    return [tuple(r) if r else ("",) for r in rd]

def check_splits():
    rng = random.Random(7)
    streams = cuts = 0
    pieces = [b"a", b",", b"\t", b";", b'"', b"\r\n", b"\n", b"\r", "é".encode(), "😀".encode(), b"\xff", b" ", b'""']
    for _ in range(1500):
        data = b"".join(rng.choice(pieces) for _ in range(rng.randrange(0, 14)))
        for sep in (",", "\t", ";"):
            for shape in ("Rectangular", "Ragged"):
                every(data, sep=sep, shape=shape)
                cuts += len(data) + 2
        streams += 1
    print(f"splits: {streams} streams, {cuts} feeds (every two-piece split and the one-byte feed) agree with whole")

def check_roundtrip():
    n = 0
    for sep, lineEnd, recs in tables():
        text = write(recs, sep, lineEnd)
        got = every(text.encode(), sep, "Ragged")
        assert got == list(recs), (recs, got)
        again = write(got, sep, lineEnd)
        assert again == text
        # copyRecord keeps each record's own ending, under either dialect:
        # mixed endings and a last record without one come back exactly.
        g = random.Random(n)
        mixed = "".join(copied(r, sep, g.choice(["CrLf", "Lf"])) for r in recs)
        if recs and g.random() < 0.5:
            mixed = mixed[:-2] if mixed.endswith("\r\n") else mixed[:-1]
        read = feedAll([mixed.encode()], ord(sep), "Ragged")
        for other in ("CrLf", "Lf"):
            assert copy(read, sep, other) == mixed, (recs, mixed)
        n += 1
    print(f"round trip: {n} generated tables read back exactly and rewrite to the same bytes")

NAMES = {"copied": copied, "copy": copy, "rows": rows, "every": every, "records": records, "whole": whole, "write": write, "Fault": Fault,
         "tables": tables, "XorShift": XorShift, "feedAll": feedAll, "readAll": readAll}

def main():
    if "--emit" in sys.argv:
        print(repr(eval(sys.argv[sys.argv.index("--emit") + 1], NAMES)))
        return
    check_todo()
    check_rfc()
    check_python()
    check_splits()
    check_roundtrip()

if __name__ == "__main__":
    main()
