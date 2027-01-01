---
title: Implementation follows the architecture and RFCs
when: [pr]
block: false
paths: ["src/**"]
---

Review the change against `docs/architecture.md` and the accepted RFCs.

- New code sits in the layer the architecture assigns to it, and talks to other layers only
  through their public interfaces.
- The change does not contradict an accepted RFC. If it changes a decision, it should come
  with a new or updated RFC.
- Errors, logging and configuration follow the conventions in the architecture document.
- Do not comment on formatting or naming; other checks handle those.
