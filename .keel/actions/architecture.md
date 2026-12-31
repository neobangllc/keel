---
title: Architecture boundaries
when: [pr]
block: true
timeout: 5
paths: ["src/**", "docs/architecture.md"]
run: keel arch-check
---

Imports follow the layers in `docs/architecture.md`: core never imports features,
commands or the CLI, and only the Anthropic provider imports the SDK.
