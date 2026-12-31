"""Third-party actions used by the generated workflow, pinned to full commit SHAs.

Updated by keel maintainers on each release (Dependabot keeps this repository's own
workflows current; ``tests/test_pins.py`` keeps these in step with them).
"""

from __future__ import annotations

CHECKOUT = ("actions/checkout", "3d3c42e5aac5ba805825da76410c181273ba90b1", "v7.0.1")
SETUP_UV = ("astral-sh/setup-uv", "36300bab3f61b84e19f32b6bd26b7897f3c7e951", "v10.4.2")


def uses(pin: tuple[str, str, str]) -> str:
    repo, sha, tag = pin
    return f"{repo}@{sha} # {tag}"
