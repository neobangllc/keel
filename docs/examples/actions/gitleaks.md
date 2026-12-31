---
title: No secrets in commits (gitleaks)
when: [push, pr, hotfix]
block: true
timeout: 5
run: |
  [ -n "$KEEL_BASE_REF" ] || exit 0
  range="$KEEL_BASE_REF..HEAD"
  if command -v gitleaks >/dev/null 2>&1; then
    gitleaks git --log-opts="$range" --redact --exit-code 1 .
  else
    docker run --rm -v "$PWD:/repo" -w /repo zricethezav/gitleaks:v8.21.2 git --log-opts="$range" --redact --exit-code 1 .
  fi
---

[gitleaks](https://github.com/gitleaks/gitleaks) scans the commits of the push or pull
request for credentials. If it finds a real secret, rotate it first; removing it from Git
history is not enough.
