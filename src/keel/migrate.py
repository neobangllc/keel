"""``keel migrate``: convert a keel v3 ``keel.yml`` into v4 action documents and docs.

Converted: explicit presets' rules and explicit rules (pattern → ``keel scan``,
path-immutable / co-change / root-guard → git scripts), custom ``run`` actions, language
CI jobs, architecture modules and forbid rules, the target branch, commit-lint and
pr-contract. Everything else is listed in the report with what to do instead.
"""

from __future__ import annotations

import posixpath
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from keel import frontmatter
from keel.actions import ACTIONS_DIR, NAME_RE
from keel.arch.model import ARCH_DOC, END, START
from keel.config import CONFIG_PATH
from keel.errors import KeelError
from keel.fsplan import Plan
from keel.repo import Git
from keel.scaffold import config_text, plan_init, release_version
from keel.templates import render

V3_CONFIG = Path("keel.yml")
V3_FILES = (
    ".keel/bin/keel",
    ".keel/answers.yml",
    ".keel/schema.json",
    ".keel/required-checks.txt",
    ".keel/baselines.txt",
)

_CODE = ["**/*.go", "**/*.py", "**/*.ts", "**/*.tsx", "**/*.js", "**/*.jsx"]
_TESTS = [
    "**/*_test.go",
    "**/tests/**",
    "**/test_*.py",
    "**/*_test.py",
    "**/*.test.*",
    "**/*.spec.*",
]
_SQL_CONCAT = {
    "type": "pattern",
    "reason": "Build SQL with parameterized queries instead of string interpolation or concatenation.",
    "include": _CODE,
    "exclude": _TESTS,
    "pattern": r"""(?i)(fmt\.Sprintf\s*\([^)]*\b(SELECT|INSERT|UPDATE|DELETE)\b|\bf["'][^"']*\b(SELECT|INSERT|UPDATE|DELETE)\b[^"']*\{|`[^`]*\b(SELECT|INSERT|UPDATE|DELETE)\b[^`]*\$\{|["']\s*(SELECT|INSERT|UPDATE|DELETE)\b[^"']*["']\s*\+)""",
}
_SQL_IMMUTABLE = {
    "type": "path-immutable",
    "reason": "Never modify or delete committed SQL migration files; add a new migration instead.",
    "include": [
        "migrations/**/*.sql",
        "**/migrations/**/*.sql",
        "db/migrate/**/*.sql",
        "**/db/migrate/**/*.sql",
    ],
}
_LOG = {
    "go": {
        "type": "pattern",
        "reason": "Use structured logging (slog) instead of fmt.Print* in production Go code.",
        "include": ["**/*.go"],
        "exclude": ["**/*_test.go", "cmd/**", "**/cmd/**", "scripts/**"],
        "pattern": r"\bfmt\.Print(?:f|ln)?\s*\(",
    },
    "node": {
        "type": "pattern",
        "reason": "Use the structured logger instead of console.log in production JS/TS code.",
        "include": ["**/*.ts", "**/*.tsx", "**/*.js", "**/*.jsx"],
        "exclude": ["**/*.test.*", "**/*.spec.*", "**/tests/**", "scripts/**"],
        "pattern": r"\bconsole\.log\s*\(",
    },
    "python": {
        "type": "pattern",
        "reason": "Use the structured logger instead of bare print() in production Python code.",
        "include": ["**/*.py"],
        "exclude": ["**/tests/**", "tests/**", "**/test_*.py", "**/*_test.py", "scripts/**"],
        "pattern": r"^\s*print\s*\(",
    },
}
_FLAKY = {
    "go": {
        "type": "pattern",
        "reason": "Avoid bare time.Sleep in Go tests; wait on explicit conditions or inject a clock.",
        "include": ["**/*_test.go"],
        "pattern": r"\btime\.Sleep\s*\(",
    },
    "node": {
        "type": "pattern",
        "reason": "Avoid bare setTimeout polling in JS/TS tests; await explicit conditions or fake timers.",
        "include": [
            "**/*.test.ts",
            "**/*.test.tsx",
            "**/*.test.js",
            "**/*.spec.ts",
            "**/*.spec.tsx",
            "**/*.spec.js",
        ],
        "pattern": r"\bsetTimeout\s*\(",
    },
    "python": {
        "type": "pattern",
        "reason": "Avoid bare time.sleep in Python tests; wait on explicit conditions or inject a clock.",
        "include": ["tests/**/*.py", "**/tests/**/*.py", "**/test_*.py", "**/*_test.py"],
        "pattern": r"\btime\.sleep\s*\(",
    },
}
_METRICS = {
    "type": "pattern",
    "reason": "High-cardinality IDs must not be metric labels; put them in traces, log fields or error tags.",
    "include": _CODE,
    "exclude": _TESTS,
    "pattern": (
        r"(?i)(?:New(?:Counter|Histogram|Gauge|Summary)Vec|CounterVec|HistogramVec|GaugeVec|SummaryVec"
        r"|WithLabelValues|MustCurryWith|WithAttributes|labelNames|\.labels\s*\("
        r"|(?:Counter|Histogram|Gauge|Summary)\s*\([^)]*\[|metric\.[A-Za-z0-9_]+\s*\("
        r"|(?:counter|histogram|gauge)\.(?:add|record|inc|observe)\s*\()"
        r".*\b(?:user_?id|tenant_?id|request_?id|trace_?id|session_?id|email|raw_?url)\b"
    ),
}
PRESET_RULES: dict[str, dict[str, dict[str, Any]]] = {
    "go-backend": {
        "sql-string-concat": _SQL_CONCAT,
        "sql-migration-immutable": _SQL_IMMUTABLE,
        "logging-contract-go": _LOG["go"],
        "flaky-tests-go": _FLAKY["go"],
    },
    "node-web": {"logging-contract-node": _LOG["node"], "flaky-tests-node": _FLAKY["node"]},
    "python-service": {
        "sql-string-concat": _SQL_CONCAT,
        "sql-migration-immutable": _SQL_IMMUTABLE,
        "logging-contract-python": _LOG["python"],
        "flaky-tests-python": _FLAKY["python"],
    },
    "observability": {"no-high-cardinality-metrics": _METRICS},
    "docker-service": {
        "dockerfile-healthcheck": {
            "type": "dockerfile",
            "check": "healthcheck",
            "reason": "Dockerfile final stage must declare a HEALTHCHECK.",
        },
        "dockerfile-non-root": {
            "type": "dockerfile",
            "check": "non-root",
            "reason": "Dockerfile final stage must run as a non-root USER.",
        },
    },
    "strict-pr": {},
}
LANGUAGE_PRESETS = {"go-backend", "node-web", "python-service"}
# keel v3 enabled these components when keel.yml had no `components:` list.
V3_DEFAULT_COMPONENTS = frozenset(
    {
        "docs",
        "ci",
        "commit-lint",
        "pr-contract",
        "secrets",
        "ratchets",
        "architecture",
        "hooks",
        "github",
        "pr-template",
        "issue-templates",
        "codeowners",
        "dependabot",
        "security-policy",
        "editorconfig",
        "gitignore",
        "ai",
    }
)


@dataclass
class Migration:
    plan: Plan
    converted: list[str] = field(default_factory=list)
    unconverted: list[str] = field(default_factory=list)
    obsolete: list[str] = field(default_factory=list)

    def report(self, *, dry_run: bool) -> list[str]:
        lines = ["keel v3 → v4 migration" + (" (dry run)" if dry_run else ""), "", "Files:"]
        lines += self.plan.describe(dry_run=dry_run)
        lines += ["", f"Converted ({len(self.converted)}):"] + [f"  ✓ {c}" for c in self.converted]
        lines += ["", f"Not converted ({len(self.unconverted)}), do these by hand:"]
        lines += [f"  ✗ {u}" for u in self.unconverted] or ["  (nothing)"]
        if self.obsolete:
            lines += ["", "keel v3 files no longer used (delete them, or rerun with --prune):"]
            lines += [f"  - {o}" for o in self.obsolete]
        lines += [
            "",
            "Next: review the new files, run `keel check`, record existing debt with",
            "`keel baseline update` if needed, then `keel sync` and commit.",
        ]
        return lines


def _action_doc(
    title: str,
    body: str,
    *,
    run: str,
    when: list[str] | None = None,
    block: bool = True,
    timeout: int | None = None,
    paths: list[str] | None = None,
    workdir: str | None = None,
) -> str:
    data: dict[str, Any] = {"title": title, "when": when or ["pr"], "block": block}
    if paths:
        data["paths"] = paths
    if timeout:
        data["timeout"] = timeout
    if workdir and workdir not in (".", ""):
        data["dir"] = workdir
    data["run"] = run
    return frontmatter.render(data, body.strip() + "\n")


def _strs(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value]


def _pathspecs(patterns: list[str], exclude: list[str] | None = None) -> str:
    specs = [shlex.quote(f":(glob){p}") for p in patterns]
    specs += [shlex.quote(f":(glob,exclude){p}") for p in exclude or []]
    return " ".join(specs)


def _scan_command(rid: str, rule: dict[str, Any]) -> str:
    parts = [
        "keel scan",
        "--rule",
        shlex.quote(rid),
        "--pattern",
        shlex.quote(str(rule["pattern"])),
    ]
    for inc in _strs(rule.get("include")):
        parts += ["--include", shlex.quote(inc)]
    for exc in _strs(rule.get("exclude")):
        parts += ["--exclude", shlex.quote(exc)]
    parts += ["--message", shlex.quote(str(rule.get("reason") or rid))]
    return " ".join(parts)


def _immutable_command(rule: dict[str, Any]) -> str:
    specs = _pathspecs(_strs(rule.get("include")), _strs(rule.get("exclude")))
    reason = shlex.quote(str(rule.get("reason") or "these files are immutable"))
    return (
        '[ -n "$KEEL_BASE_REF" ] || exit 0\n'
        f'changed=$(git diff --name-only --diff-filter=MD "$KEEL_BASE_REF" -- {specs})\n'
        'if [ -n "$changed" ]; then\n'
        "  printf '%s\\n' \"$changed\"\n"
        f"  echo {reason}\n"
        "  exit 1\n"
        "fi\n"
    )


def _cochange_command(rule: dict[str, Any]) -> str:
    reason = shlex.quote(str(rule.get("reason") or "required companion files were not updated"))
    return (
        '[ -n "$KEEL_BASE_REF" ] || exit 0\n'
        f'when=$(git diff --name-only "$KEEL_BASE_REF" -- {_pathspecs(_strs(rule.get("when")))})\n'
        '[ -n "$when" ] || exit 0\n'
        f'req=$(git diff --name-only "$KEEL_BASE_REF" -- {_pathspecs(_strs(rule.get("require")))})\n'
        'if [ -z "$req" ]; then\n'
        "  printf 'changed: %s\\n' $when\n"
        f"  echo {reason}\n"
        "  exit 1\n"
        "fi\n"
    )


def _case_pattern(p: str) -> str:
    p = p.rstrip("/")
    return p if re.fullmatch(r"[A-Za-z0-9._*?\-]+", p) else shlex.quote(p)


def _rootguard_command(rule: dict[str, Any]) -> str:
    allowed = "|".join(_case_pattern(p) for p in _strs(rule.get("allow")))
    reason = shlex.quote(str(rule.get("reason") or "unexpected entry in the repository root"))
    return (
        "bad=$(git ls-files | cut -d/ -f1 | sort -u | while read -r entry; do\n"
        f'  case "$entry" in {allowed}) ;; *) echo "$entry" ;; esac\n'
        "done)\n"
        'if [ -n "$bad" ]; then\n'
        "  printf '%s\\n' \"$bad\"\n"
        f"  echo {reason}\n"
        "  exit 1\n"
        "fi\n"
    )


def _slug(value: str) -> str:
    s = re.sub(r"[^A-Za-z0-9-]+", "-", value).strip("-").lower()
    return s or "root"


def _effective_rules(cfg: dict[str, Any], m: Migration) -> dict[str, dict[str, Any]]:
    presets = [str(p) for p in cfg.get("presets") or []]
    rules: dict[str, dict[str, Any]] = {}
    for p in presets:
        if p not in PRESET_RULES:
            m.unconverted.append(f"preset {p!r}: unknown or removed in v3; nothing to convert")
            continue
        for rid, rdef in PRESET_RULES[p].items():
            rules[rid] = dict(rdef)
    if "observability" in presets:
        for lang, preset in (
            ("go", "go-backend"),
            ("node", "node-web"),
            ("python", "python-service"),
        ):
            if preset in presets or lang in (cfg.get("languages") or {}):
                rules.setdefault(f"logging-contract-{lang}", dict(_LOG[lang]))
    if not any(p in LANGUAGE_PRESETS for p in presets):
        m.unconverted.append(
            "keel v3 added SQL, logging and flaky-test rules implicitly when no language preset was "
            "listed; v4 has no implicit rules. Copy the ones you want from docs/examples/actions/"
        )
    for rid, rdef in (cfg.get("rules") or {}).items():
        if not isinstance(rdef, dict):
            continue
        rules[str(rid)] = {**rules.get(str(rid), {}), **rdef}
    return rules


def _convert_rule(rid: str, rule: dict[str, Any], m: Migration, used: set[str]) -> None:
    if rule.get("enabled") is False:
        m.converted.append(f"rule {rid}: disabled in v3, not migrated")
        return
    rtype = str(rule.get("type", "pattern")).lower()
    rtype = {"regex": "pattern", "git-diff-immutable": "path-immutable"}.get(rtype, rtype)
    name = _unique(_slug(rid), used)
    reason = str(rule.get("reason") or rule.get("message") or rule.get("description") or rid)
    body = f"{reason}\n\nMigrated from keel v3 rule `{rid}` (type: {rtype})."
    if rtype == "pattern" and rule.get("pattern"):
        run = _scan_command(rid, rule)
    elif rtype == "path-immutable" and rule.get("include"):
        run = _immutable_command(rule)
    elif rtype == "co-change" and rule.get("when") and rule.get("require"):
        run = _cochange_command(rule)
    elif rtype == "root-guard" and rule.get("allow"):
        run = _rootguard_command(rule)
    elif rtype == "dockerfile":
        m.unconverted.append(
            f"rule {rid} (dockerfile {rule.get('check', '')}): no v4 equivalent; "
            "see docs/examples/actions/hadolint.md (DL3002 non-root) or write an AI action"
        )
        used.discard(name)
        return
    else:
        m.unconverted.append(f"rule {rid}: type {rtype!r} is incomplete or unknown")
        used.discard(name)
        return
    m.plan.create(ACTIONS_DIR / f"{name}.md", _action_doc(reason[:80], body, run=run))
    m.converted.append(f"rule {rid} → .keel/actions/{name}.md")


def _unique(name: str, used: set[str]) -> str:
    base = name[:60] if NAME_RE.match(name[:60]) else "action"
    candidate, n = base, 2
    while candidate in used:
        candidate = f"{base}-{n}"
        n += 1
    used.add(candidate)
    return candidate


def _convert_languages(cfg: dict[str, Any], m: Migration, used: set[str]) -> None:
    comps = cfg.get("components")
    ci_on = "ci" in (comps if isinstance(comps, list) else V3_DEFAULT_COMPONENTS)
    langs = dict(cfg.get("languages") or {})
    presets = set(cfg.get("presets") or [])
    for lang, preset in (("go", "go-backend"), ("node", "node-web"), ("python", "python-service")):
        if preset in presets and not langs.get(lang):
            langs[lang] = [{"dir": "."}]
    if not ci_on:
        return
    for lang, projects in langs.items():
        for proj in projects or []:
            if not isinstance(proj, dict):
                continue
            workdir = str(proj.get("dir") or ".")
            name = _unique(f"{lang}-{_slug(workdir) if workdir != '.' else 'ci'}", used)
            paths = None if workdir == "." else [f"{workdir.rstrip('/')}/**"]
            if lang == "go":
                pkgs = str(proj.get("packages") or "./...")
                run = (
                    'out=$(gofmt -s -l .); if [ -n "$out" ]; then echo "needs gofmt -s:"; echo "$out"; exit 1; fi\n'
                    f"go vet {pkgs}\ngo test -race -cover {pkgs}\n"
                )
                note = "golangci-lint and govulncheck from v3 are not included; add them to `run` if you use them."
            elif lang == "node":
                scripts = str(proj.get("scripts") or "lint test build").split()
                run = (
                    "if [ -f pnpm-lock.yaml ]; then pm=pnpm; pnpm install --frozen-lockfile\n"
                    "elif [ -f yarn.lock ]; then pm=yarn; yarn install --frozen-lockfile\n"
                    "else pm=npm; npm ci; fi\n"
                    + "".join(f"$pm run --if-present {s}\n" for s in scripts)
                )
                note = "The v3 dependency audit job is not included."
            else:
                test = str(proj.get("test_command") or "uv run --with pytest pytest")
                run = f"uvx ruff check .\nuvx ruff format --check .\n{test}\n"
                note = "The v3 pip-audit job is not included."
            body = f"{lang} checks for `{workdir}`. {note}\n\nMigrated from the keel v3 `ci` component."
            m.plan.create(
                ACTIONS_DIR / f"{name}.md",
                _action_doc(
                    f"{lang} checks ({workdir})",
                    body,
                    run=run,
                    timeout=20,
                    paths=paths,
                    workdir=workdir,
                ),
            )
            m.converted.append(f"languages.{lang} ({workdir}) → .keel/actions/{name}.md")


def _convert_actions(cfg: dict[str, Any], m: Migration, used: set[str]) -> None:
    for name, act in (cfg.get("actions") or {}).items():
        if not isinstance(act, dict):
            continue
        if act.get("uses"):
            m.unconverted.append(
                f"actions.{name}: `uses: {act['uses']}` is a GitHub Action and cannot run locally; "
                "rewrite it as a `run:` command or keep it in your own workflow"
            )
            continue
        if not act.get("run"):
            continue
        new = _unique(_slug(str(name)), used)
        paths = _strs(act.get("paths")) or None
        timeout = act.get("timeout") if isinstance(act.get("timeout"), int) else None
        body = f"Custom check `{name}` migrated from keel v3 `actions:`."
        doc = _action_doc(
            str(name),
            body,
            run=str(act["run"]),
            block=bool(act.get("required", True)),
            timeout=timeout,
            paths=paths,
            workdir=act.get("dir") or act.get("working_directory"),
        )
        m.plan.create(ACTIONS_DIR / f"{new}.md", doc)
        m.converted.append(f"actions.{name} → .keel/actions/{new}.md")


def _modules_block(arch: dict[str, Any]) -> str:
    modules = []
    names: set[str] = set()
    for item in arch.get("modules") or []:
        if not isinstance(item, dict) or not item.get("path"):
            continue
        path = str(item["path"]).strip().rstrip("/")
        name = _unique(_slug(posixpath.basename(path) or path), names)
        entry: dict[str, Any] = {"name": name, "paths": [path]}
        if item.get("summary"):
            entry["summary"] = str(item["summary"])
        if item.get("owner"):
            entry["owner"] = str(item["owner"])
        modules.append(entry)
    forbid = []
    for idx, f in enumerate(arch.get("forbid") or []):
        if not isinstance(f, dict) or f.get("enabled") is False:
            continue
        entry = {
            "id": str(f.get("id") or f"forbid-{idx + 1}"),
            "from": _strs(f.get("from")),
            "import": _strs(f.get("import")),
        }
        if f.get("reason") or f.get("message"):
            entry["reason"] = str(f.get("reason") or f.get("message"))
        if f.get("exclude"):
            entry["exclude"] = _strs(f.get("exclude"))
        forbid.append(entry)
    data: dict[str, Any] = {"modules": modules, "forbid": forbid}
    if arch.get("exclude"):
        data["exclude"] = _strs(arch.get("exclude"))
    dumped = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100).strip()
    return f"{START}\n```yaml\n{dumped}\n```\n{END}"


def _convert_architecture(git: Git, cfg: dict[str, Any], m: Migration, used: set[str]) -> None:
    arch = cfg.get("architecture")
    if not isinstance(arch, dict) or not (arch.get("modules") or arch.get("forbid")):
        return
    block = _modules_block(arch)
    path = git.root / ARCH_DOC
    template = render("architecture.md")
    t_start, t_end = template.find(START), template.find(END) + len(END)
    if path.is_file():
        text = path.read_text(encoding="utf-8")
        s, e = text.find(START), text.find(END)
        new = (
            text[:s] + block + text[e + len(END) :]
            if s >= 0 and e > s
            else text.rstrip("\n")
            + "\n\n## Modules and dependencies (machine-readable)\n\n"
            + block
            + "\n"
        )
        m.plan.changes = [c for c in m.plan.changes if c.path != ARCH_DOC]
        m.plan.write(ARCH_DOC, new)
    else:
        m.plan.changes = [c for c in m.plan.changes if c.path != ARCH_DOC]
        m.plan.write(ARCH_DOC, template[:t_start] + block + template[t_end:])
    m.converted.append(
        f"architecture (modules: {len(arch.get('modules') or [])}, forbid: {len(arch.get('forbid') or [])}) "
        f"→ {ARCH_DOC} keel:modules block; add `may_import` to turn module boundaries on"
    )
    name = _unique("architecture", used)
    m.plan.create(
        ACTIONS_DIR / f"{name}.md",
        _action_doc(
            "Architecture boundaries",
            "Imports follow the modules and dependency rules in "
            "docs/architecture.md. Migrated from keel v3 `architecture:`.",
            run="keel arch-check",
        ),
    )


def plan_migration(git: Git, *, prune: bool = False) -> Migration:
    path = git.root / V3_CONFIG
    if not path.is_file():
        raise KeelError("no keel v3 keel.yml in the repository root; nothing to migrate")
    try:
        cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise KeelError(f"keel.yml is not valid YAML: {exc}") from exc
    if not isinstance(cfg, dict) or cfg.get("version") != 1:
        raise KeelError("keel.yml is not a keel v3 configuration (expected `version: 1`)")
    plan, _notes = plan_init(git, resolve_sha=False)
    m = Migration(plan)
    used: set[str] = set()
    raw_gh = cfg.get("github")
    gh: dict[str, Any] = raw_gh if isinstance(raw_gh, dict) else {}
    branch = str(gh.get("branch") or "main")
    plan.changes = [c for c in plan.changes if c.path != CONFIG_PATH]
    plan.create(CONFIG_PATH, config_text(branch, release_version(), None))
    m.converted.append(
        f"github.branch → .keel/config.yml branches: [{branch}] (add more branches there)"
    )
    comps = cfg.get("components")
    enabled = set(comps) if isinstance(comps, list) else set(V3_DEFAULT_COMPONENTS)

    def on(component: str) -> bool:
        return component in enabled

    for rid, rule in _effective_rules(cfg, m).items():
        _convert_rule(rid, rule, m, used)
    _convert_actions(cfg, m, used)
    _convert_languages(cfg, m, used)
    _convert_architecture(git, cfg, m, used)
    if on("commit-lint"):
        plan.create(ACTIONS_DIR / f"{_unique('pr-title', used)}.md", render("actions/pr-title.md"))
        m.converted.append("commit-lint → .keel/actions/pr-title.md")
    if on("pr-contract") or "strict-pr" in (cfg.get("presets") or []):
        require = bool(gh.get("require_issue", "strict-pr" in (cfg.get("presets") or [])))
        plan.create(
            ACTIONS_DIR / f"{_unique('pr-description', used)}.md",
            render("actions/pr-description.md", require_issue=str(require)),
        )
        m.converted.append(
            f"pr-contract (require_issue: {require}) → .keel/actions/pr-description.md"
        )
    if on("secrets"):
        m.unconverted.append("secrets (gitleaks): see docs/examples/actions/gitleaks.md")
    for key in (
        "ci_mode",
        "ci_caller_job",
        "aggregate_gate",
        "skip_draft",
        "codeowners",
        "commit_scopes",
    ):
        if key in gh:
            m.unconverted.append(
                f"github.{key}: no v4 equivalent (the generated workflow always has one `verify` gate)"
            )
    for comp in (
        "hooks",
        "pr-template",
        "issue-templates",
        "codeowners",
        "dependabot",
        "security-policy",
        "editorconfig",
        "gitignore",
        "ai",
        "docs",
        "release",
    ):
        if on(comp):
            m.unconverted.append(
                f"component {comp}: its files stay in the repository; keel v4 no longer manages them"
            )
    if (git.root / ".keel/baselines.txt").is_file():
        m.unconverted.append(
            ".keel/baselines.txt: v3 fingerprints cannot be mapped; run `keel baseline update`"
        )
    for rel in (*V3_FILES, str(V3_CONFIG)):
        if (git.root / rel).exists():
            if prune:
                plan.delete(rel)
            else:
                m.obsolete.append(rel)
    return m
