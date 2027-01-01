"""``keel rfc ...`` and ``keel action ...``."""

from __future__ import annotations

import datetime as dt
import os
import re
import shlex
import subprocess
import unicodedata
from pathlib import Path

from keel import actions as actions_mod
from keel import frontmatter, rfc
from keel.actions import ACTIONS_DIR, Stage
from keel.errors import ConfigError, KeelError
from keel.findings import Baseline
from keel.repo import Git
from keel.templates import render

# ------------------------------------------------------------------ RFCs


def slugify(title: str) -> str:
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-")
    return slug[:60].rstrip("-") or "rfc"


def rfc_new(git: Git, title: str, *, today: dt.date | None = None) -> Path:
    title = title.strip()
    if not title:
        raise KeelError("the RFC needs a title")
    existing = rfc.load_all(git.root)
    number = max((r.number for r in existing), default=0) + 1
    rel = rfc.RFC_DIR / f"{number:04d}-{slugify(title)}.md"
    ident = git.run("var", "GIT_AUTHOR_IDENT", check=False)
    author = ident.split("<", 1)[0].strip() or "unknown"
    date = (today or dt.date.today()).isoformat()
    template = git.root / rfc.RFC_DIR / "0000-template.md"
    if template.is_file():
        data, body = frontmatter.split(template.read_text(encoding="utf-8"), str(template))
        data.update({"title": title, "status": "draft", "created": date, "authors": [author]})
        body = re.sub(r"(?m)^#\s+.*$", f"# {title}", body, count=1)
        text = frontmatter.render(data, body)
    else:
        text = render("rfc-template.md", title=title.replace('"', "'"), date=date, author=author)
    path = git.root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return rel


def find_rfc(git: Git, number: int) -> rfc.RFC:
    for r in rfc.load_all(git.root):
        if r.number == number:
            return r
    raise KeelError(f"no RFC {number:04d} in {rfc.RFC_DIR}")


def rfc_list(git: Git) -> list[str]:
    rows = rfc.load_all(git.root)
    if not rows:
        return ["no RFCs yet (create one with: keel rfc new '<title>')"]
    return [f"{r.number:04d}  {r.status:<10}  {r.title}" for r in rows]


def rfc_status(git: Git, number: int, status: str, *, superseded_by: int | None = None) -> rfc.RFC:
    if status not in rfc.STATUSES:
        raise KeelError(f"status must be one of {', '.join(rfc.STATUSES)}")
    target = find_rfc(git, number)
    path = git.root / target.path
    data, body = frontmatter.split(path.read_text(encoding="utf-8"), str(target.path))
    data["status"] = status
    if superseded_by is not None:
        find_rfc(git, superseded_by)
        data["superseded_by"] = superseded_by
    path.write_text(frontmatter.render(data, body), encoding="utf-8")
    return find_rfc(git, number)


# ------------------------------------------------------------------ actions


def action_list(git: Git) -> list[str]:
    acts = actions_mod.load_all(git.root)
    if not acts:
        return ["no actions yet (create one with: keel action new <name>)"]
    width = max(len(a.name) for a in acts)
    out = []
    for a in acts:
        when = ",".join(s.value for s in a.when)
        block = "blocks" if a.block else "warns"
        out.append(f"{a.name.ljust(width)}  {when:<16} {block:<6}  {a.kind:<7}  {a.title}")
    return out


def action_new(
    git: Git,
    name: str,
    *,
    run: str | None = None,
    title: str | None = None,
    when: list[str] | None = None,
    block: bool | None = None,
    source: str | None = None,
) -> Path:
    path = actions_mod.action_path(git.root, name)
    if path.exists():
        raise KeelError(f"{path.relative_to(git.root)} already exists")
    clash = [a.name for a in actions_mod.load_all(git.root) if a.name.lower() == name.lower()]
    if clash:
        raise KeelError(f"an action named {clash[0]!r} already exists (names are case-insensitive)")
    template = "action-command.md" if run else "action-ai.md"
    text = source if source is not None else render(template, title=title or name, run=run or "")
    data, body = frontmatter.split(text, template)
    if source is not None and run:
        data["run"] = run
    if when:
        stages = [Stage(w).value for w in when]
        data["when"] = stages
    if block is not None:
        data["block"] = block
    if title:
        data["title"] = title
    text = frontmatter.render(data, body)
    actions_mod.parse(name, text, path.relative_to(git.root))  # validate before writing
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path.relative_to(git.root)


def action_show(git: Git, name: str) -> str:
    action = actions_mod.load_one(git.root, name)
    return (git.root / action.path).read_text(encoding="utf-8")


def action_edit(git: Git, name: str, *, editor: str | None = None) -> Path:
    action = actions_mod.load_one(git.root, name)
    path = git.root / action.path
    command = editor or os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
    subprocess.run([*shlex.split(command), str(path)], check=False)
    try:
        actions_mod.parse(name, path.read_text(encoding="utf-8"), action.path)
    except ConfigError as exc:
        raise KeelError(f"saved, but the action is now invalid: {exc}") from exc
    return action.path


def action_rm(git: Git, name: str) -> Path:
    action = actions_mod.load_one(git.root, name)
    (git.root / action.path).unlink()
    baseline = Baseline.load(git.root)
    if name in baseline.entries:
        baseline.set(name, set())
        baseline.save(git.root)
    return action.path


def action_rename(git: Git, old: str, new: str) -> Path:
    action = actions_mod.load_one(git.root, old)
    target = actions_mod.action_path(git.root, new)
    if target.exists() and target.resolve() != (git.root / action.path).resolve():
        raise KeelError(f"{target.relative_to(git.root)} already exists")
    tmp = git.root / ACTIONS_DIR / f".{old}.renaming"
    (git.root / action.path).rename(tmp)
    tmp.rename(target)
    baseline = Baseline.load(git.root)
    if old in baseline.entries:
        baseline.set(new, baseline.accepted(old))
        baseline.set(old, set())
        baseline.save(git.root)
    return target.relative_to(git.root)


def action_set(
    git: Git, name: str, updates: dict[str, object], unset: list[str] | None = None
) -> Path:
    """Change frontmatter fields without an editor; the body is kept. Validated before writing."""
    action = actions_mod.load_one(git.root, name)
    path = git.root / action.path
    data, body = frontmatter.split(path.read_text(encoding="utf-8"), str(action.path))
    for key in unset or []:
        if key not in actions_mod.FIELDS:
            raise KeelError(f"cannot unset unknown field {key!r}")
        data.pop(key, None)
    data.update({k: v for k, v in updates.items() if v is not None})
    text = frontmatter.render(data, body)
    actions_mod.parse(name, text, action.path)  # raises ConfigError with the reason
    path.write_text(text, encoding="utf-8")
    return action.path
