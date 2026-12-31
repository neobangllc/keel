---
title: {title}
when: [pr]
block: false
---

Describe the rule the AI reviewer checks the diff against. Be specific: what is required,
what is not allowed, and what a good change looks like. For example:

- Data access goes through the repository layer; handlers never run SQL directly.
- New endpoints validate input and return errors in the shape described in docs/architecture.md.
