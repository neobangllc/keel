---
title: Trivy (vulnerabilities, secrets, misconfiguration)
when: [pr]
block: true
timeout: 15
run: |
  args="fs --scanners vuln,secret,misconfig --severity HIGH,CRITICAL --exit-code 1 --ignore-unfixed"
  if command -v trivy >/dev/null 2>&1; then
    trivy $args .
  else
    docker run --rm -v "$PWD:/src" -w /src aquasec/trivy:0.58.1 $args .
  fi
---

[Trivy](https://trivy.dev) scans dependency lockfiles, secrets and IaC/Dockerfile
misconfiguration. High and critical issues with a fix available fail the check. Pin the
image by digest (`aquasec/trivy@sha256:…`) for reproducible results.
