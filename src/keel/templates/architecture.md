# Architecture

> The technical design of this repository. People and AI assistants read this before
> changing code; AI review actions check changes against it. Keep it short and current.
> Larger changes to the design go through an RFC (`keel rfc new '<title>'`).

## Context

What the system does, for whom, and the constraints that shape it (scale, latency,
compliance, team size).

## Layers

From the outside in, and the direction dependencies may point. For example:

| Layer | Responsibility | May depend on |
| --- | --- | --- |
| api | HTTP/RPC handlers, request validation, auth | service |
| service | business rules, transactions | domain, repository |
| domain | entities and pure logic | (nothing) |
| repository | persistence | domain |

## Modules

The main modules, what each owns, and who maintains it.

## Dependency rules

- Dependencies point inwards; the domain layer imports no framework or I/O library.
- Modules talk through their public interfaces, never each other's internals.

## Technology choices

Language and runtime versions, frameworks, storage, messaging, and why. Link the RFC
that made each choice.

## Cross-cutting concerns

Errors, logging and observability, configuration, security, testing strategy.

## Modules and dependencies (machine-readable)

`keel arch-check` reads this block. Use it from an action (`run: keel arch-check`).
Paths are relative to the repository root. A module without `may_import` may import
anything; `may_import: []` allows no other module.

<!-- keel:modules -->
```yaml
modules: []
#  - name: api
#    paths: [src/app/api]
#    may_import: [service]
#  - name: service
#    paths: [src/app/service]
#    may_import: [domain, repository]
#  - name: domain
#    paths: [src/app/domain]
#    may_import: []
#  - name: repository
#    paths: [src/app/repository]
#    may_import: [domain]
forbid: []
#  - id: domain-is-pure
#    from: ["src/app/domain/**"]
#    import: [sqlalchemy, requests, "net/http"]
#    reason: The domain layer stays free of I/O.
```
<!-- /keel:modules -->
