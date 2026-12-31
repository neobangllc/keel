---
title: Semgrep
when: [pr]
block: true
timeout: 15
run: |
  uvx --from semgrep semgrep scan --config p/default --metrics off --quiet --json --output semgrep.json . || true
  python3 - <<'PY'
  import json, os
  results = json.load(open("semgrep.json")).get("results", [])
  findings = [
      {
          "rule": r["check_id"],
          "path": r["path"],
          "line": r["start"]["line"],
          "message": r["extra"]["message"].strip().splitlines()[0],
          "severity": "warning" if r["extra"].get("severity") == "INFO" else "error",
      }
      for r in results
  ]
  json.dump({"version": 1, "findings": findings}, open(os.environ["KEEL_FINDINGS_FILE"], "w"))
  print(f"semgrep: {len(findings)} finding(s)")
  PY
  rm -f semgrep.json
---

[Semgrep](https://semgrep.dev) rules (`p/default`; use your own ruleset with `--config`).
Results are converted to the keel findings protocol, so existing findings can be
baselined (`keel baseline update --action semgrep`) while new ones fail.
