---
title: PR title follows Conventional Commits
when: [pr, hotfix]
block: true
timeout: 2
run: |
  python3 - <<'PY'
  import json, os, re, sys
  path = os.environ.get("GITHUB_EVENT_PATH")
  if not path:
      print("not running for a GitHub pull request; skipped")
      sys.exit(0)
  title = (json.load(open(path)).get("pull_request") or {}).get("title") or ""
  types = "feat|fix|perf|refactor|docs|test|build|ci|chore|revert"
  if title.startswith('Revert "') or re.match(rf"^({types})(\([\w./-]+\))?!?: \S.{{0,71}}$", title):
      print(f"ok: {title}")
      sys.exit(0)
  print(f"PR title must be '<type>(<scope>): <subject>' (types: {types.replace('|', ', ')}), got: {title!r}")
  sys.exit(1)
  PY
---

The pull request title becomes the squash-merge commit message, so it follows
[Conventional Commits](https://www.conventionalcommits.org/): `feat(api): add pagination`.
The subject may be written in any language.
