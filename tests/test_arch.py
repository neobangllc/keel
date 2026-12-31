from __future__ import annotations

from pathlib import Path

import pytest

from keel.arch import check, imports, model
from keel.errors import ConfigError
from tests.conftest import Repo

DOC = """# Architecture

Prose for humans.

<!-- keel:modules -->
```yaml
modules:
  - name: api
    paths: [app/api, web/src/api]
    may_import: [domain]
  - name: domain
    path: app/domain
    may_import: []
  - name: db
    paths: [app/db]
  - name: svc
    paths: [svc/internal/http]
    may_import: []
  - name: store
    paths: [svc/internal/store]
  - name: ui
    paths: [web/src/ui]
    imports_as: ["@ui"]
forbid:
  - id: domain-no-io
    from: ["app/domain/**"]
    import: [requests, "sql*"]
    reason: the domain layer stays pure
python_roots: [.]
exclude: ["**/generated/**"]
```
<!-- /keel:modules -->
"""


def _findings(repo: Repo) -> list[tuple[str, str]]:
    arch = model.load(repo.root)
    from keel.repo import Git

    files = Git(repo.root).ls_files()
    return [(f.location(), f.rule) for f in check.check(repo.root, arch, files)]


def test_python_relative_imports_cannot_bypass(repo: Repo) -> None:
    repo.write("docs/architecture.md", DOC)
    for pkg in ("app", "app/api", "app/db", "app/domain"):
        repo.write(f"{pkg}/__init__.py", "")
    repo.write("app/db/models.py", "X = 1\n")
    repo.write("app/api/abs.py", "from app.db import models\n")
    repo.write("app/api/rel1.py", "from ..db import models\n")
    repo.write("app/api/rel2.py", "from ..db.models import X\n")
    repo.write("app/api/rel3.py", "from .. import db\n")
    repo.write("app/api/ok.py", "from ..domain import x\nfrom . import sibling\nimport os\n")
    repo.write("app/api/allowed.py", "from ..db import models  # keel:allow api->db\n")
    repo.write(
        "app/domain/io.py",
        "import requests\nfrom sqlalchemy import select\nfrom ..api import abs\n",
    )
    repo.write("app/domain/generated/x.py", "import requests\n")
    found = _findings(repo)
    assert ("app/api/abs.py:1", "api->db") in found
    assert ("app/api/rel1.py:1", "api->db") in found
    assert ("app/api/rel2.py:1", "api->db") in found
    assert ("app/api/rel3.py:1", "api->db") in found
    assert ("app/domain/io.py:1", "domain-no-io") in found
    assert ("app/domain/io.py:2", "domain-no-io") in found
    assert ("app/domain/io.py:3", "domain->api") in found
    assert not [
        f
        for f in found
        if f[0].startswith(("app/api/ok.py", "app/api/allowed.py", "app/domain/generated"))
    ]


def test_forbid_matches_resolved_relative_python(repo: Repo) -> None:
    repo.write(
        "docs/architecture.md",
        "<!-- keel:modules -->\n```yaml\nforbid:\n  - id: no-db\n    from: app/api/**\n    import: [app.db]\n```\n<!-- /keel:modules -->\n",
    )
    repo.write("app/api/x.py", "from ..db import session\n")
    assert _findings(repo) == [("app/api/x.py:1", "no-db")]


def test_typescript(repo: Repo) -> None:
    repo.write("docs/architecture.md", DOC)
    repo.write(
        "web/src/api/client.ts",
        "import { a } from '../ui/button'\n// import x from '../ui/commented'\n"
        "import type { T } from '@ui/types'\nconst y = require('./local')\nexport * from '../ui/z'\n",
    )
    found = _findings(repo)
    assert found == [
        ("web/src/api/client.ts:1", "api->ui"),
        ("web/src/api/client.ts:3", "api->ui"),
        ("web/src/api/client.ts:5", "api->ui"),
    ]


def test_go(repo: Repo) -> None:
    repo.write("docs/architecture.md", DOC)
    repo.write("svc/go.mod", "module example.com/svc\n\ngo 1.22\n")
    repo.write(
        "svc/internal/http/h.go",
        'package http\n\nimport (\n\t"fmt"\n\t// "example.com/svc/internal/commented"\n'
        '\tst "example.com/svc/internal/store"\n)\n\nimport "example.com/svc/internal/http/sub"\n\nfunc F() {}\n',
    )
    assert _findings(repo) == [("svc/internal/http/h.go:6", "svc->store")]


def test_go_import_parsing_edge_cases() -> None:
    text = 'package x\n/* block\n comment */ import "a"\nimport ( "b" )\nimport (\n "c" /* x */\n)\nvar v = 1\nimport "late"\n'
    assert imports.go_imports(text) == [(3, "a"), (4, "b"), (6, "c")]
    assert imports.go_module_path("go 1.22\n") is None
    assert imports.go_resolve("other.com/x", {"": "example.com/m"}) == ()
    assert imports.go_resolve("example.com/m", {"": "example.com/m"}) == ("",)


def test_python_syntax_error_fallback() -> None:
    out = imports.python_imports(
        "pkg/mod.py", "import a, b.c\nfrom ..x import y, z\ndef (:\n", (".",)
    )
    assert [(i.line, i.raw) for i in out] == [(1, "a"), (1, "b.c"), (2, "..x")]
    assert out[2].names == ("x",)


def test_python_src_roots() -> None:
    (imp,) = imports.python_imports("src/app/api/v.py", "from ..db import s\n", ("src", "."))
    assert imp.paths == ("src/app/db",)
    assert imp.names == ("app.db",)
    (imp,) = imports.python_imports("a.py", "from ... import x\n", (".",))
    assert imp.names == ("x",)


@pytest.mark.parametrize(
    ("block", "message"),
    [
        ("modules: {}", "'modules' must be a list"),
        ("modules: [1]", "must be a mapping"),
        ("modules: [{name: 'bad name', paths: [a]}]", "'name'"),
        ("modules: [{name: a, paths: [a]}, {name: a, paths: [b]}]", "duplicate"),
        ("modules: [{name: a}]", "needs 'paths'"),
        ("modules: [{name: a, paths: [a], may_import: [zz]}]", "unknown module 'zz'"),
        ("modules: [{name: a, paths: [a], mayimport: []}]", "did you mean 'may_import'"),
        ("forbid: {}", "'forbid' must be a list"),
        ("forbid: [1]", "must be a mapping"),
        ("forbid: [{from: a}]", "needs 'from' and 'import'"),
        ("forbid: [{from: a, import: b, id: 3}]", "must be strings"),
        ("- x", "must be a YAML mapping"),
        ("a: [", "invalid YAML"),
        ("python_roots: [1]", "list of non-empty strings"),
    ],
)
def test_model_errors(block: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        model.parse(f"<!-- keel:modules -->\n```yaml\n{block}\n```\n<!-- /keel:modules -->\n")


def test_model_block_errors(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="no '<!-- keel:modules -->' block"):
        model.parse("# nothing")
    with pytest.raises(ConfigError, match="no closing"):
        model.parse("<!-- keel:modules -->\n```yaml\n```")
    with pytest.raises(ConfigError, match="fenced block"):
        model.parse("<!-- keel:modules -->\nno fence\n<!-- /keel:modules -->")
    with pytest.raises(ConfigError, match="not found"):
        model.load(tmp_path)
    assert (
        model.parse("<!-- keel:modules -->\n```yaml\n\n```\n<!-- /keel:modules -->").modules == ()
    )


def test_only_and_unreadable_and_unrelated(repo: Repo) -> None:
    repo.write("docs/architecture.md", DOC)
    repo.write("app/api/x.py", "from app.db import m\n")
    repo.write("app/api/y.py", "from app.db import m\n")
    repo.write("app/api/notes.txt", "from app.db import m\n")
    repo.write("other/z.py", "from app.db import m\n")
    arch = model.load(repo.root)
    files = [
        "app/api/x.py",
        "app/api/y.py",
        "app/api/notes.txt",
        "other/z.py",
        "app/api/missing.py",
    ]
    found = check.check(repo.root, arch, files, only={"app/api/y.py", "app/api/missing.py"})
    assert [f.path for f in found] == ["app/api/y.py"]


def test_import_matches() -> None:
    assert check.import_matches("app.db.models", "app.db")
    assert check.import_matches("app/db/x", "app/db")
    assert not check.import_matches("app.dbx", "app.db")
    assert check.import_matches("sqlalchemy", "sql*")


def test_file_modules_and_from_package_imports(repo: Repo) -> None:
    repo.write(
        "docs/architecture.md",
        "<!-- keel:modules -->\n```yaml\npython_roots: [src]\nmodules:\n"
        "  - {name: cli, paths: [src/pkg/cli.py]}\n"
        "  - {name: core, paths: [src/pkg/core.py, src/pkg/util], may_import: []}\n"
        "  - {name: web, paths: [web/src/app], may_import: []}\n"
        "  - {name: lib, paths: [web/src/lib/format.ts]}\n"
        "```\n<!-- /keel:modules -->\n",
    )
    repo.write("src/pkg/core.py", "from pkg import cli\n")
    repo.write("src/pkg/util/x.py", "import pkg.cli\nfrom pkg.util import y\n")
    repo.write("web/src/app/page.ts", "import { f } from '../lib/format'\n")
    assert _findings(repo) == [
        ("src/pkg/core.py:1", "core->cli"),
        ("src/pkg/util/x.py:1", "core->cli"),
        ("web/src/app/page.ts:1", "web->lib"),
    ]
