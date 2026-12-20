# CSV · phase 2

`src/CSV.ob` already provides a heap-free reader with no imports. Its scanner tracks counters and flags. `CSV.Field` contains row, column, start, count and last. Row and column start at one, stream byte positions at zero. A caller supplies one scratch array for the decoded field. Retain only the delivered prefix before the next call overwrites it.

```oberon
ASSERT(CSV.Reset(scan, CSV.Comma, LEN(scratch), 64));
code := CSV.Next(scan, chunk, pos, used, scratch, field);
WHILE code = CSV.Ready DO
  CopyField(scratch, field.count, field.last);
  code := CSV.Next(scan, chunk, pos, used, scratch, field)
END
```

Reset once per stream. On NeedInput refill input and retain unfinished scratch. At true EOF call Finish until End, consuming any final field. ShortBuffer and InvalidRange permit retry without consuming. On syntax or budget failures inspect ErrorAt and reset. The reader preserves NUL, non-ASCII bytes and quoted newlines, accepts LF and CRLF and rejects a lone CR outside quotes. It does no implicit type conversion.

## Next slice — symmetric writer

- [x] Add `CSV.Writer` as a separate module retaining only delimiter and row progress. Emit complete fields transactionally into existing byte storage.

```oberon
PROCEDURE Init*(VAR w: Writer; separator: BYTE; maxColumns: INTEGER): BOOLEAN;
PROCEDURE Append*(VAR w: Writer; src: ARRAY OF BYTE; start, count: INTEGER;
                  last: BOOLEAN; VAR dst: ARRAY OF BYTE; VAR used: INTEGER): INTEGER;
PROCEDURE Finish*(w: Writer): INTEGER;
```

Use comma and 64 columns in the introductory example. Quote any payload containing delimiter, DQUOTE, CR or LF. Double interior quotes. Emit any leading separator and final CRLF in the same commit as field bytes. Empty final field must survive reading. Preflight all counts against remaining room without adding unchecked lengths. Keep src and dst disjoint. On NoSpace preserve bytes, used and column, allowing the caller to drain or grow and retry. An incomplete row at Finish returns Incomplete with state retained. Add a streaming field variant only if real records routinely exceed output storage.

## Acceptance

- [x] Complete Bosun and legacy parity, preserving the reader regression. Test every split in `a,"b\r\nc","d""e"\r\n` using actual control bytes. Compare payload, offsets and final flags. Exercise empty input, blank rows, trailing delimiters, malformed closing quote, tab separation, binary NUL, oversized field and changing scratch size.
- [x] Complete the writer round-trip replay through the existing scanner at all chunk boundaries on the approved compiler profiles. Force a one-byte shortage between doubled quotes and before the last LF. Assert identical retry output.
- [ ] Keep CSV byte-oriented. Defer BOM policy, spreadsheet sanitization, column headers, row transactions and schema mapping to explicit layers.
