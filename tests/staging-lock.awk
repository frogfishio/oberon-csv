/^capsule_sha256 = "[0-9a-f]+"$/ {
  digest = $3; gsub(/"/, "", digest); n++
}
END {
  if (n != 1 || length(digest) != 64) exit 1
  print digest "  " capsule > output
}
