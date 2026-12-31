# Findings and the baseline

## The findings protocol

A `run:` command can report individual problems instead of only an exit code. keel sets
`KEEL_FINDINGS_FILE`; write JSON there:

```json
{
  "version": 1,
  "findings": [
    {"rule": "sql-concat", "path": "app/db.py", "line": 12,
     "message": "SQL built with an f-string", "severity": "error"}
  ]
}
```

| Field | Required | Meaning |
| --- | --- | --- |
| `rule` | yes | identifier of the rule that found it |
| `message` | yes | what is wrong |
| `path`, `line` | no | location |
| `severity` | no | `error` (default) or `warning`; warnings never fail |
| `fingerprint` | no | stable identity; default: hash of rule, path and message (not the line, so moving code keeps the identity) |

When the file exists, keel ignores exit codes 0 and 1 and decides from the findings (other
exit codes are errors). `keel arch-check` and `keel scan` write this format; wrap any other
tool (semgrep, trivy, …) with a few lines of `jq` or Python to do the same.

## The baseline: `.keel/baseline.json`

Adopting a check on an existing code base usually starts with known violations. Record them
once:

```bash
keel baseline update --action sql-safety
```

```json
{"version": 1, "actions": {"sql-safety": ["3f2a…", "9c41…"]}}
```

From then on the action fails only for findings that are not in the baseline. Fixed
findings are reported ("2 fixed (run `keel baseline prune`)"):

```bash
keel baseline prune
```

**The baseline only shrinks.** A pull request that adds entries for an action that already
existed on the base branch fails the `keel-baseline` check. A new action may start with a
baseline in the same pull request that adds it.
