/^MODULE Main;$/ { copying = 1 }
copying { print > output }
/^END Main\.$/ && copying { done = 1; copying = 0 }
END { if (!done) exit 1 }
