---
title: PR description explains the change
when: [pr]
block: true
timeout: 2
run: |
  python3 - <<'PY'
  import json, os, re, sys
  REQUIRED_SECTIONS = ["What and why", "Impact and risk"]
  REQUIRE_ISSUE = {require_issue}
  path = os.environ.get("GITHUB_EVENT_PATH")
  if not path:
      print("not running for a GitHub pull request; skipped")
      sys.exit(0)
  pr = json.load(open(path)).get("pull_request") or {}
  if (pr.get("user") or {}).get("login", "").endswith("[bot]"):
      sys.exit(0)
  body = re.sub(r"<!--.*?-->", "", pr.get("body") or "", flags=re.S)
  sections, current = {}, None
  for line in body.splitlines():
      m = re.match(r"^##\s+(.+?)\s*$", line)
      if m:
          current = m.group(1).strip().lower()
          sections[current] = ""
      elif current is not None:
          sections[current] += line + "\n"
  errors = []
  for name in REQUIRED_SECTIONS:
      text = sections.get(name.lower(), "").strip()
      if sum(c.isalnum() for c in text) < 3 or text.lower() in ("n/a", "none", "todo", "tbd"):
          errors.append(f"section '## {name}' is missing or empty")
  if REQUIRE_ISSUE and not re.search(r"(?i)\b(close[sd]?|fix(e[sd])?|resolve[sd]?)\s*:?\s*([\w.-]+/[\w.-]+)?#\d+|https://github\.com/[\w.-]+/[\w.-]+/issues/\d+", body):
      errors.append("link an issue, e.g. 'Closes #123'")
  for e in errors:
      print(e)
  sys.exit(1 if errors else 0)
  PY
---

Reviewers need to know what changed, why, and what could break. The pull request
description has a `## What and why` and an `## Impact and risk` section with real content.
