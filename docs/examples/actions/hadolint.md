---
title: Dockerfile lint (hadolint)
when: [pr]
block: true
paths: ["**/Dockerfile", "**/Dockerfile.*", "**/*.Dockerfile"]
timeout: 5
run: |
  # Dockerfiles only: skip BuildKit ignore files such as Dockerfile.dockerignore.
  files=$(grep -E '(^|/)(Dockerfile(\.[^/]+)?|[^/]+\.Dockerfile)$' "$KEEL_CHANGED_FILES_PATH" | grep -v '\.dockerignore$' || true)
  [ -n "$files" ] || exit 0
  status=0
  for f in $files; do
    echo "== $f"
    if command -v hadolint >/dev/null 2>&1; then
      hadolint "$f" || status=1
    else
      docker run --rm -i hadolint/hadolint:v2.12.0 hadolint - < "$f" || status=1
    fi
  done
  exit $status
---

[hadolint](https://github.com/hadolint/hadolint) checks changed Dockerfiles: pinned base
images, no `latest`, a non-root user (DL3002), `HEALTHCHECK` hygiene and shell best
practices. Configure rules in `.hadolint.yaml`.
