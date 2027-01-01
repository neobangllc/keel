"""Small Go, TypeScript and Python repositories used by the onboarding tests."""

from __future__ import annotations

from tests.conftest import Repo


def go_repo(repo: Repo) -> None:
    repo.write("go.mod", "module example.com/shop\n\ngo 1.23\n")
    repo.write(
        "internal/api/handler.go",
        'package api\n\nimport "example.com/shop/internal/store"\n\nvar _ = store.X\n',
    )
    repo.write("internal/store/store.go", "package store\n\nvar X = 1\n")
    repo.write("internal/store/store_test.go", "package store\n")
    repo.write(
        "cmd/server/main.go",
        'package main\n\nimport _ "example.com/shop/internal/api"\n\nfunc main() {}\n',
    )
    repo.write("deploy/migrations/001_init.sql", "create table t (id int);\n")
    repo.write("Dockerfile", "FROM golang:1.23\n")
    repo.write("Dockerfile.dockerignore", "vendor\n")
    repo.write(".golangci.yml", "linters: {}\n")
    repo.write(
        ".github/workflows/ci.yml",
        "name: ci\non: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    env:\n      PG_DSN: postgres://x\n"
        "    steps:\n      - run: go test -race ./...\n      - run: |\n          echo building\n          go build ./...\n",
    )
    repo.commit("feat: go service")


def ts_repo(repo: Repo) -> None:
    repo.write(
        "package.json",
        '{"name": "shop", "scripts": {"test": "vitest", "lint": "eslint .", "typecheck": "tsc --noEmit", '
        '"format": "prettier --check ."}}',
    )
    repo.write("pnpm-lock.yaml", "lockfileVersion: 9\n")
    repo.write("tsconfig.json", "{}\n")
    repo.write("eslint.config.js", "export default []\n")
    repo.write(
        "src/api/handler.ts", "import { q } from '../db/client'\nexport const h = () => q()\n"
    )
    repo.write("src/db/client.ts", "export const q = () => 1\n")
    repo.write(
        "src/ui/view.ts",
        "import { h } from '../api/handler'\nimport { q } from '../db/client'\nexport const v = [h, q]\n",
    )
    repo.commit("feat: ts app")


def py_repo(repo: Repo) -> None:
    repo.write(
        "pyproject.toml",
        '[project]\nname = "shop"\n[tool.ruff]\nline-length = 100\n[tool.mypy]\nstrict = true\n[tool.pytest.ini_options]\n',
    )
    repo.write("uv.lock", "version = 1\n")
    repo.write("src/shop/__init__.py", "")
    repo.write("src/shop/cli.py", "from shop.api import views\n")
    repo.write("src/shop/api/__init__.py", "")
    repo.write("src/shop/api/views.py", "from ..db import models\n")
    repo.write("src/shop/db/__init__.py", "")
    repo.write("src/shop/db/models.py", "X = 1\n")
    repo.write("tests/test_x.py", "def test_x():\n    assert True\n")
    repo.write(
        "Makefile", ".PHONY: test\ntest:\n\tpytest\nlint:\n\truff check\nbuild: dist\nX := 1\n"
    )
    repo.commit("fix: python package")
