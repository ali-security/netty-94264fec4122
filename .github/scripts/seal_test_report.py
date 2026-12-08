#!/usr/bin/env python3
# Prints a compact test summary (per module and overall) and every skipped test
# grouped by its skip reason, read from the surefire/failsafe XML reports, so the
# result is the last output of the build job.
import collections
import glob
import os
import re
import sys
import xml.etree.ElementTree as ET

root = sys.argv[1] if len(sys.argv) > 1 else "."
leg_note = sys.argv[2] if len(sys.argv) > 2 else ""
reports = sorted(
    glob.glob(os.path.join(root, "**/target/surefire-reports/TEST-*.xml"), recursive=True)
    + glob.glob(os.path.join(root, "**/target/failsafe-reports/TEST-*.xml"), recursive=True)
)

FRAMEWORK = ("org.junit.", "org.assertj.", "org.opentest4j.", "java.", "jdk.", "sun.")
FRAME = re.compile(r"at ([\w$.]+)\.[\w$<>]+\(([\w$]+\.java):(\d+)\)")
_source_cache = {}


def assumption_site(blob):
    """Source line of the first project frame in an aborted assumption's stack."""
    for cls, fname, lineno in FRAME.findall(blob):
        if cls.startswith(FRAMEWORK):
            continue
        rel = os.path.join(cls.split("$")[0].rsplit(".", 1)[0].replace(".", "/"), fname)
        if rel not in _source_cache:
            hits = glob.glob(os.path.join(root, "*", "src", "*", "java", rel))
            _source_cache[rel] = open(hits[0]).read().splitlines() if hits else None
        lines = _source_cache[rel]
        if lines and 0 < int(lineno) <= len(lines):
            return "%s: %s" % (fname, " ".join(lines[int(lineno) - 1].split())[:110])
        return None
    return None


def normalize(message, blob):
    reason = " ".join(message.split())
    # JUnit 5 reports a bare @Disabled as "<method signature> is @Disabled".
    if reason.endswith(" is @Disabled"):
        return "@Disabled in source (no reason text)"
    reason = re.sub(r"^org\.opentest4j\.TestAbortedException: ", "", reason)
    reason = re.sub(r" at [\w$.<>/]+\(.*$", "", reason)
    reason = re.sub(r"^Disabled on JRE version: \S+ ==> ", "Disabled on this JRE: ", reason)
    if reason.startswith(("Assumption failed", "assumption was not met")):
        # The message alone ("assumption is not true") names no cause; the
        # assume call at the reported source line does.
        site = assumption_site(blob)
        if site:
            message = reason.split(":", 1)[1].strip() if ":" in reason else reason
            if re.match(r"(assumption is not (true|false)|Expecting value to be true but was false)$", message):
                return "assume failed at " + site
            return ("%s; assume at %s" % (message, site))[:200]
    return reason[:200]


per_module = collections.OrderedDict()
skips = collections.defaultdict(list)
for path in reports:
    module = os.path.relpath(path, root).split("/target/")[0]
    counts = per_module.setdefault(module, [0, 0, 0, 0])
    try:
        tree = ET.parse(path)
    except ET.ParseError as exc:
        print("WARN: cannot parse %s: %s" % (path, exc))
        continue
    for case in tree.getroot().iter("testcase"):
        counts[0] += 1
        name = "%s.%s" % (case.get("classname", "?").split(".")[-1], case.get("name", "?"))
        skipped = case.find("skipped")
        if case.find("failure") is not None:
            counts[2] += 1
        elif case.find("error") is not None:
            counts[3] += 1
        elif skipped is not None:
            counts[1] += 1
            blob = " ".join(filter(None, [skipped.get("message"), skipped.text]))
            message = skipped.get("message") or (skipped.text or "").strip() or "no reason given"
            reason = normalize(message, blob)
            skips[reason].append("%s/%s" % (module, name))

total = [sum(c[i] for c in per_module.values()) for i in range(4)]
print("=" * 72)
print("TEST SUMMARY (from %d surefire/failsafe XML reports)" % len(reports))
print("=" * 72)
print("Modules with test reports: %d; modules with failures/errors: %s" % (
    len(per_module), ", ".join(m for m, c in per_module.items() if c[2] or c[3]) or "none"))
if leg_note:
    print("NOTE (this leg): " + leg_note)
print("-" * 72)
print("SKIPPED TESTS BY REASON (%d skipped, %d distinct reasons)" % (total[1], len(skips)))
budget = 15000
for reason, tests in sorted(skips.items(), key=lambda kv: -len(kv[1])):
    names = sorted(set(t.split("(")[0] for t in tests))
    more = "" if len(names) <= 1 else " (+%d more)" % (len(names) - 1)
    entry = ("SKIP x%d [%s]: %s" % (len(tests), reason[:150], names[0]))[:205] + more
    budget -= len(entry) + 30
    if budget < 0:
        print("SKIP ... remaining reasons omitted for length (full list in surefire-reports)")
        break
    print(entry)
h2spec_pom = os.path.join(root, "testsuite-http2", "pom.xml")
if os.path.exists(h2spec_pom):
    excluded = open(h2spec_pom).read().count("<excludeSpec>")
    print("NOTE h2spec (testsuite-http2): %d spec cases are listed in testsuite-http2/pom.xml <excludeSpecs> as "
          "known upstream deviations; the h2spec plugin reports any of them that fail as 'ignored'." % excluded)
print("-" * 72)
print("TOTAL: tests run=%d, passed=%d, skipped=%d, failures=%d, errors=%d"
      % (total[0], total[0] - total[1] - total[2] - total[3], total[1], total[2], total[3]))
