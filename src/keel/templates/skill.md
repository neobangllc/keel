---
name: keel
description: Set up or change keel code review checks in this repository (architecture doc, RFCs, .keel/actions). Use when the user asks to set up keel, add or change a keel check, or make a change pass keel.
---

# keel

keel's own commands tell you what to do. Run:

```bash
keel guide agent      # the full playbook: rules, steps, questions to ask the user
keel setup status     # where setup stands and the single next step
```

Follow the playbook exactly. In short: work on a branch and open a pull request, never run
`keel sync --github` without the user's consent, never read API key values, and ask the
user before choosing the design rules and the checks.
