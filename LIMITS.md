# Limits

This library holds nothing to a number of its own. You choose the longest field
and the widest row when you call `Reset`, and your arrays hold what is read and
written. Nothing limits how many rows or bytes a file has: they are counted in
64-bit integers, which at 100 MB a second would last about 2,900 years.
