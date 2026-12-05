#!/usr/bin/env python3
"""Say whether a Dependabot pull request keeps every dependency on its major version.

.github/workflows/dependabot-automerge.yml runs this from main (never from the
pull request's branch) with the pull request's title as the only argument and
the messages of Dependabot's commits on stdin. It prints one line:
``non-major: ...``, ``major: ...`` or ``unknown: ...``. The workflow merges only
on ``non-major``; the other two wait for a person.

Dependabot ends each commit message with an ``updated-dependencies`` block.
Version updates, grouped or not and Docker digest refreshes included, give each
dependency an ``update-type``. Security updates and requirement-range updates
leave it out: for a single dependency the old version is then read from the
title (``bump X from A to B`` or ``update X requirement from R to S``), the new
one from ``dependency-version``, and their leading numbers compared, as
Dependabot itself does. A new version past an upper bound of the old
requirement (``sqlmodel>=0.0.50,<0.1`` to 0.1.0) counts as major too: that cap
was set by hand. Anything else, such as a commit SHA bump, is unknown.

Runs on the GitHub runner's own python3, so it keeps to the standard library.
"""

from __future__ import annotations

import re
import sys

NON_MAJOR = ("version-update:semver-minor", "version-update:semver-patch")
_BLOCK = re.compile(r"^updated-dependencies:\n(.*?)^\.\.\.$", re.MULTILINE | re.DOTALL)
_FIELD = re.compile(r"^(- |  )([a-z-]+):[ \t]*(.*)$")
_TITLE = re.compile(r"\b(?:bump|update) (\S+) (?:requirement )?from (\S+) to (\S+)")
_VERSION = re.compile(r"(?:>=|==|~=|=|\^|~)?v?(\d+)(?:\.[0-9A-Za-z.+-]*)?")
_NUMBERS = re.compile(r"v?(\d+(?:\.\d+)*)")
_CAP = re.compile(r"<(=?)v?(\d+(?:\.\d+)*)\S*")


def dependencies(messages: str) -> list[dict[str, str]]:
    """Every entry of every ``updated-dependencies`` block in the messages."""
    found: list[dict[str, str]] = []
    for block in _BLOCK.findall(messages):
        for line in block.splitlines():
            field = _FIELD.match(line)
            if not field:
                continue
            if field.group(1) == "- ":
                found.append({})
            if found:
                found[-1][field.group(2)] = field.group(3).strip().strip("\"'")
    return found


def major(spec: str) -> int | None:
    """The major version of a version, or of the lowest one a requirement allows.

    None for anything that is not a version, such as a digest or a commit SHA.
    """
    for part in re.split(r"[,\s]+", spec.strip("`")):
        if part.startswith(("<", "!=")) or (
            part.startswith(">") and not part.startswith(">=")
        ):
            continue
        version = _VERSION.fullmatch(part)
        if version:
            return int(version.group(1))
    return None


def crossed_cap(spec: str, version: str) -> str | None:
    """The upper bound (``<X`` or ``<=X``) in a requirement that version is past."""
    numbers = _NUMBERS.match(version)
    if not numbers:
        return None
    target = tuple(int(n) for n in numbers.group(1).split("."))
    for part in re.split(r"[,\s]+", spec):
        cap = _CAP.fullmatch(part)
        if not cap:
            continue
        limit = tuple(int(n) for n in cap.group(2).split("."))
        if target > limit or (target == limit and not cap.group(1)):
            return part
    return None


def verdict(title: str, messages: str) -> str:
    deps = dependencies(messages)
    if not deps:
        return "unknown: no updated-dependencies block in Dependabot's commits"
    majors = [
        d.get("dependency-name", "?")
        for d in deps
        if d.get("update-type") == "version-update:semver-major"
    ]
    if majors:
        return f"major: {', '.join(majors)}"
    if all(d.get("update-type") in NON_MAJOR for d in deps):
        return "non-major: every update is a minor or patch update"
    named = _TITLE.search(title)
    if len(deps) == 1 and named and named.group(1) == deps[0].get("dependency-name"):
        name, version = named.group(1), deps[0].get("dependency-version", "")
        old, new = major(named.group(2)), major(version)
        if old is not None and new is not None:
            cap = crossed_cap(named.group(2), version)
            if cap:
                return f"major: {name} {version} is past the {cap} it was held to"
            if old == new:
                return f"non-major: {name} stays on major version {old}"
            return f"major: {name} moves from major version {old} to {new}"
    return "unknown: cannot tell whether this crosses a major version"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(f"usage: {argv[0]} TITLE < commit-messages", file=sys.stderr)
        return 2
    print(verdict(argv[1], sys.stdin.read()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
