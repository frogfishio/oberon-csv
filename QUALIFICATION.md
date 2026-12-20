# CSV 0.1.0 qualification

This MIT-licensed, dependency-free candidate retains the streaming reader and
adds a transactional writer. Publication requires separate authorization. The
[original tests](evidence/archive/tests) and [baseline inventory](evidence/archive/inputs.sha256)
preserve prior inputs. The formerly active runner matched the archive byte for
byte and was removed after parity and shared-caller verification.

Terra dist authored the public client and distribution; Terra runner authored
the writer and tooling. Astra independently reviewed and ran the candidate on
Victus Linux x86-64. The pinned published Oberon 1.0.0+build-371 executable
SHA-256 is `1ad0fb64d32d69ad56d1055f87935aae6462aa99c4d7b04912b751e0f1f65c1f`.
The three profiles use one compiler: debug (plain), optimized (`-O`) and
heap-free (`-O --heap none`). Evidence is local and unsigned.

## Promises and cases

| ID | Promise | Fixed public-client cases |
|---|---|---|
| READ | Decode stream chunks and retain field metadata | Original 4,096 partitions of a 13-byte sample; every two-chunk split of the 17-byte CRLF and escaped-quote sample, with payload, offsets and final flags |
| RECOVER | Diagnose bad input and permit documented retries | Original malformed, sticky error and field limit cases; invalid ranges, ShortBuffer before and after partial input, scanner copy and preserved progress |
| WRITE | Emit complete fields atomically and support retry | Exact writer-reader round trip at all 18 two-chunk boundaries; shortages between doubled quotes and at final LF; second-field shortage and exact-fit retry, output guards and used/state preservation; isolated CR and LF fields each refuse four bytes, retry into five and decode at all six splits |
| ROW | Preserve row width, empty fields and byte payload | Column rejection and retry, empty final field, a single empty CRLF row, custom tab separator with NUL and 255, nonzero source interval and writer reuse |

Counts describe fixed loops, not assertion telemetry. The independent literal
sample defines both bytes on the wire and decoded fields. The sample in the
README uses comma and 64 columns and retries a short output from a public
consumer.

## Mutation and runner comparison

The review corrected a gap: a field containing both CR and LF could remain
quoted after either quote trigger was deleted. The updated
[public client](tests/src/Main.ob) checks each byte separately, including a
four-byte refusal with unchanged bytes, used count and writer state; an
exact-fit five-byte retry; and one decoded field at each of six splits.

| Case | Change | Debug | Optimized | Heap-free |
|---|---|---:|---:|---:|
| clean | Unchanged | 0 | 0 | 0 |
| reader-quote | Drop decoded escaped quote | 41 | 41 | 41 |
| writer-space | Change used on NoSpace | 42 | 42 | 42 |
| writer-quote | Omit duplicate encoded quote | 43 | 43 | 43 |
| writer-cr | Delete CR quote trigger | 44 | 44 | 44 |
| writer-lf | Delete LF quote trigger | 45 | 45 | 45 |
| wrong | Change reader preflight expected count | 41 | 41 | 41 |
| restored | Unchanged | 0 | 0 | 0 |

Astra ran both Bosun and the comparison-only legacy driver for all eight cases
in each profile. All 24 pairs matched expected client exits and executable
SHA-256. The [review matrix](evidence/assignment-003/review/matrix.json),
patches, logs and gate records retain observations. The [wrong-oracle patch](evidence/wrong-oracle.diff)
is a runner control, not mutation detection. The [original 18-pair matrix](evidence/assignment-003/matrix.json)
and its logs remain intact; its [input inventory](evidence/assignment-003/review/historical-inputs.sha256),
[consumer lock](evidence/assignment-003/review/historical-consumer.lock) and
[wrong-oracle patch](evidence/assignment-003/review/historical-wrong-oracle.diff)
identify the earlier candidate.

Run `bosun list --json` and `bosun check`. For each profile run `bosun test
compiler=ABS scratch=ABS profile=PROFILE`, then separate `bosun mutate`
invocations for `reader-quote`, `writer-space`, `writer-quote`, `writer-cr`
and `writer-lf`, and a restored test. Use a fresh scratch and a separate
Victus gate unit per invocation. Compare the client exit; a build error is not
mutation detection. The previous runner is archived and the comparison-only
driver selects one case per gate unit.

The initial [shared-runner attempt](evidence/assignment-003/review/csv.shared.log)
failed before testing because the private copy omitted the reference
specifications directory. After that directory was included, the
[shared retry](evidence/assignment-003/review/csv.shared2.log) passed one
heap-free CSV suite with the same clean executable digest.

## Distribution

The reviewed capsule SHA-256 is
`ec9a6304ad58f68c8d4421032f3b692abcdbe93a0866273d491c2286eda60d2c`.
Astra repeated pack, clean install and frozen restore against a read-only local
fixture. Install passed 19 steps, restore passed 16, and each fetched the
capsule once. Installed files and locks matched, and both examples passed with
executable SHA-256
`df7e59eeb2b8cec43b8c3931d983a843a510d6072a171e34960d912af6145b11`.
The [consumer lock](evidence/assignment-003/consumer.lock) SHA-256 is
`4c723834af25a12ffa32c3e79a725fe913b86cc871e248ef26dc7e76e57d3dd7`.
The [review logs and gate records](evidence/assignment-003/review/) include
pack, installation, restore and shell argument checks. The local fixture does
not establish public registry availability. The [current input inventory](evidence/assignment-003/inputs.sha256)
covers source, tests, examples, Bosun, manifest, README and license; evidence
and this record are excluded.

## Oberon Patterns

CSV reuses [live prefix](../oberon-ecosystem/patterns/bytes.md#1-live-prefix):
`Next` consumes only the supplied interval, and an unfinished decoded field
occupies the scratch prefix. The [`Partitions` and `SplitError` public-client](tests/src/Main.ob)
cases preserve input position and scratch across refills. [Keep on escape](../oberon-ecosystem/patterns/lifetimes.md#4-keep-on-escape)
applies when a caller retains a delivered field: copy the prefix before the
next call. A scanner copy alone is not a complete continuation; the caller
also copies unfinished scratch and input progress, as `SplitError` does.

The writer reuses [preflight and commit](../oberon-ecosystem/patterns/bytes.md#3-preflight-and-commit)
for one field at a time. [`WriterCases`](tests/src/Main.ob) refuses a short second field without
changing its output or row progress and then retries at exact capacity. The
single-CR and single-LF cases independently exercise the same boundary.
The patterns already describe these ownership and retry rules; no new shared
handbook entry is proposed. This disposition refers to the candidate and
review evidence in this record, not a public registry release.
