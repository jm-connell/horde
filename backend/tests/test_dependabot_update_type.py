"""scripts/dependabot_update_type.py: only a Dependabot pull request that keeps
every dependency on its major version is merged without a person.

Most titles and metadata are copied from this repository's Dependabot pull
requests; the rest follow the same formats."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "dependabot_update_type.py"

_spec = importlib.util.spec_from_file_location("dependabot_update_type", SCRIPT)
assert _spec and _spec.loader
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
verdict = _module.verdict


def _message(*dependencies: str) -> str:
    body = "".join(dependencies)
    return (
        "deps: bump something\n\nBumps something.\n\n---\n"
        f"updated-dependencies:\n{body}...\n\n"
        "Signed-off-by: dependabot[bot] <support@github.com>\n"
    )


def _dep(name: str, version: str, update_type: str | None = None) -> str:
    lines = (
        f"- dependency-name: {name}\n"
        f"  dependency-version: {version}\n"
        "  dependency-type: direct:production\n"
    )
    if update_type:
        lines += f"  update-type: version-update:semver-{update_type}\n"
    return lines


NON_MAJOR = [
    pytest.param(
        "deps(desktop): bump the desktop-minor-patch group in /desktop with 2 updates",
        _message(
            _dep('"@types/node"', "26.6.11", "patch"),
            _dep("vitest", "5.1.2", "patch"),
        ),
        id="grouped minor/patch",
    ),
    pytest.param(
        "deps(docker): bump python from `3fe1a0b` to `e60ad02`",
        _message(_dep("python", "3.14.10-slim-bookworm", "patch")),
        id="docker digest refresh",
    ),
    pytest.param(
        "deps(backend): bump types-psutil from 7.2.2.20261111 to "
        "7.2.2.20261122 in /backend",
        _message(_dep("types-psutil", "7.2.2.20261122", "patch")),
        id="four-part version",
    ),
    pytest.param(
        "deps(frontend): bump cross-spawn from 7.0.6 to 7.1.2 in /frontend",
        _message(_dep("cross-spawn", "7.1.2")),
        id="security update, no update-type",
    ),
    pytest.param(
        "deps(backend): update numpy requirement from <3,>=2.5.4 to >=2.5.5,<3 "
        "in /backend",
        _message(_dep("numpy", "2.5.5")),
        id="requirement range, upper bound first",
    ),
    pytest.param(
        "deps(backend): update sqlmodel requirement from <0.1,>=0.0.49 to "
        ">=0.0.50,<0.1 in /backend",
        _message(_dep("sqlmodel", "0.0.50")),
        id="requirement range on 0.x",
    ),
    pytest.param(
        "deps(backend): update pytest requirement from >=9.1.1 to >=9.2.0 in /backend",
        _message(_dep("pytest", "9.2.0")),
        id="requirement floor only",
    ),
    pytest.param(
        "deps(frontend): bump @types/node from 26.1.0 to 26.6.6 in /frontend",
        _message(_dep('"@types/node"', "26.6.6")),
        id="scoped name, quoted in the metadata",
    ),
]


@pytest.mark.parametrize(("title", "messages"), NON_MAJOR)
def test_a_minor_or_patch_update_may_merge(title: str, messages: str) -> None:
    assert verdict(title, messages).startswith("non-major:")


MAJOR = [
    pytest.param(
        "deps(desktop): bump typescript from 5.9.3 to 7.0.2 in /desktop",
        _message(_dep("typescript", "7.0.2", "major")),
        id="major with update-type",
    ),
    pytest.param(
        "deps(desktop): bump the desktop-minor-patch group in /desktop with 2 updates",
        _message(_dep("vitest", "5.1.2", "patch"), _dep("electron", "41.0.0", "major")),
        id="one major among several",
    ),
    pytest.param(
        "deps(frontend): bump cross-spawn from 6.0.6 to 7.1.2 in /frontend",
        _message(_dep("cross-spawn", "7.1.2")),
        id="security update across a major",
    ),
    pytest.param(
        "deps(backend): update numpy requirement from <3,>=2.5.4 to >=3.0.0,<4 "
        "in /backend",
        _message(_dep("numpy", "3.0.0")),
        id="requirement range across a major",
    ),
    pytest.param(
        "deps(backend): update sqlmodel requirement from <0.1,>=0.0.50 to "
        ">=0.1.0,<0.2 in /backend",
        _message(_dep("sqlmodel", "0.1.0")),
        id="requirement range past its own cap",
    ),
    pytest.param(
        "deps(backend): update foo requirement from >=2.4,<=2.5 to >=2.5.1,<=2.6 "
        "in /backend",
        _message(_dep("foo", "2.5.1")),
        id="requirement range past an inclusive cap",
    ),
]


@pytest.mark.parametrize(("title", "messages"), MAJOR)
def test_a_major_update_waits(title: str, messages: str) -> None:
    assert verdict(title, messages).startswith("major:")


UNKNOWN = [
    pytest.param(
        "deps(ci): bump aquasecurity/trivy-action from "
        "a9c7b0f06e461e9d4b4d1711f154ee024b8d7ab8 to "
        "ed142fd0673e97e23eac54620cfb913e5ce36c25",
        _message(
            _dep(
                "aquasecurity/trivy-action", "ed142fd0673e97e23eac54620cfb913e5ce36c25"
            )
        ),
        id="commit SHA bump",
    ),
    pytest.param(
        "deps(frontend): bump cross-spawn and minimatch in /frontend",
        _message(_dep("cross-spawn", "7.1.2"), _dep("minimatch", "11.0.2")),
        id="several dependencies without update-type",
    ),
    pytest.param(
        "deps(frontend): bump minimatch from 10.0.1 to 10.0.3 in /frontend",
        _message(_dep("cross-spawn", "7.1.2")),
        id="title names another dependency",
    ),
    pytest.param(
        "Bump everything",
        "A commit somebody wrote by hand.\n",
        id="no metadata block",
    ),
]


@pytest.mark.parametrize(("title", "messages"), UNKNOWN)
def test_an_update_it_cannot_classify_waits(title: str, messages: str) -> None:
    assert verdict(title, messages).startswith("unknown:")


def test_the_command_line_prints_the_verdict() -> None:
    done = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "deps(desktop): bump typescript from 5.9.3 to 7.0.2 in /desktop",
        ],
        input=_message(_dep("typescript", "7.0.2", "major")),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("major:")
    assert done.stdout.count("\n") == 1
