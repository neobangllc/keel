# Architecture check: `keel arch-check`

`docs/architecture.md` is written for people. One fenced block in it is for machines;
`keel arch-check` enforces it. keel never runs it on its own: add an action.

```markdown
---
title: Architecture boundaries
when: [pr]
run: keel arch-check
---

Imports follow the layers in docs/architecture.md.
```

## The `keel:modules` block

````markdown
<!-- keel:modules -->
```yaml
modules:
  - name: api
    paths: [src/app/api, web/src/api]
    may_import: [service]
  - name: service
    paths: [src/app/service]
    may_import: [domain, repository]
  - name: domain
    paths: [src/app/domain]
    may_import: []
  - name: repository
    paths: [src/app/repository]
    may_import: [domain]
  - name: ui
    paths: [web/src/ui]
    imports_as: ["@ui"]
forbid:
  - id: domain-is-pure
    from: ["src/app/domain/**"]
    import: [sqlalchemy, requests, "net/http"]
    reason: The domain layer stays free of I/O.
python_roots: [src, .]
exclude: ["**/generated/**"]
```
<!-- /keel:modules -->
````

- **modules**: `paths` are directories or files. A file belongs to the module with the
  longest matching path. `may_import` lists the other modules it may import; **omitting it
  allows everything**, `[]` allows nothing. Imports inside the same module are always
  allowed. `imports_as` adds import prefixes that mean this module (TypeScript path
  aliases).
- **forbid**: files matching `from` (globs, minus `exclude`) must not import anything
  matching `import`. An entry matches the import and everything below it (`app.db` matches
  `app.db.models`; `internal/db` matches `internal/db/x`); globs work too (`sql*`).
- **python_roots**: directories where Python packages start (default `.` and `src`).
- **exclude**: files never checked (dependencies, build output and virtual environments are
  always excluded).

## Test files

Tests usually may import anything: fixtures, fakes, a shared test database. The recommended
block excludes them, and `keel arch modules --draft` does so, listing test-only imports
separately:

| Language | `exclude` patterns |
| --- | --- |
| Go | `**/*_test.go`, `**/testdata/**` |
| TypeScript / JavaScript | `**/*.test.*`, `**/*.spec.*`, `**/__tests__/**` |
| Python | `**/test_*.py`, `**/*_test.py`, `**/tests/**`, `**/conftest.py` |

To keep production code away from test helpers, add a forbid rule, e.g.
`{id: no-test-helpers, from: ["internal/**"], exclude: ["**/*_test.go"], import: ["internal/testdb"]}`.

## From directories to layers

`keel arch modules --draft` proposes one module per directory, which is too fine for most
services. Group directories into layers (outermost first; a layer may import the layers
after it) and let keel compute the layer-to-layer imports and violations on today's code:

```bash
keel arch modules --group web=cmd,internal/http --group service=internal/service,internal/orders \
                  --group store=internal/repository --group core=internal/model
```

The output lists the imports between layers (production and test separately), each
violation with example locations, the directories that are in no layer yet, and a
`keel:modules` block for exactly these layers (`--json` → `draft_block`). Existing
violations become baseline entries with `keel baseline init`.

## How imports are resolved

| Language | Imports read | Resolution |
| --- | --- | --- |
| Python | `import a.b`, `from a.b import c`, relative `from ..db import x` (parsed with `ast`) | dotted names → paths under each of `python_roots`; **relative imports are resolved against the file's package**, so `from ..db import x` in `app/api/v.py` is `app.db` |
| TypeScript / JavaScript | `import … from`, `export … from`, side-effect imports, `require()`, `import()` (comments ignored) | relative paths against the file; others by `imports_as` |
| Go | single and grouped `import` (comments ignored) | module path from the nearest `go.mod` → repository path |

Comments and strings never count as imports. A line with `keel:allow <rule>` is accepted
(for module rules the rule is `source->target`, e.g. `keel:allow api->db`).

## Output

One finding per violation (`module 'api' imports 'db' …`). With `KEEL_FINDINGS_FILE` set
(inside `keel check`), findings are written in the [findings protocol](findings.md), so
existing violations can be baselined while new ones fail.
