"""Third-party actions used by the generated workflow, pinned to full commit SHAs.

Updated by keel maintainers on each release (Dependabot keeps this repository's own
workflows current; ``tests/test_pins.py`` keeps these in step with them).
"""

from __future__ import annotations

CHECKOUT = ("actions/checkout", "3d3c42e5aac5ba805825da76410c181273ba90b1", "v7.0.1")
SETUP_UV = ("astral-sh/setup-uv", "36300bab3f61b84e19f32b6bd26b7897f3c7e951", "v10.4.2")
SETUP_GO = ("actions/setup-go", "d8cbb8045d7f43706b9177cceb36c1f91a6644d5", "v7.1.0")
SETUP_NODE = ("actions/setup-node", "8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce", "v7.2.0")
SETUP_PYTHON = ("actions/setup-python", "6d4fd22b20465ccc0f7354476588e8df7c9ca0e0", "v7.1.0")
PNPM = ("pnpm/action-setup", "73e46992e05b19abd31f2f3c20e0e7370d762115", "v6.1.1")


def uses(pin: tuple[str, str, str]) -> str:
    repo, sha, tag = pin
    return f"{repo}@{sha} # {tag}"
