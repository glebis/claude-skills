"""Parse and bump plain x.y.z versions. Pre-release and build tags are not supported."""
import re
from dataclasses import dataclass


class ReleaseError(Exception):
    """User-facing, recoverable error."""


@dataclass(frozen=True)
class Version:
    major: int
    minor: int
    patch: int

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"


# --- SemVer ----------------------------------------------------------------

_SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def parse_version(s: str) -> Version:
    m = _SEMVER.match(s.strip())
    if not m:
        raise ReleaseError(f"not a SemVer x.y.z: {s!r}")
    return Version(int(m[1]), int(m[2]), int(m[3]))


def bump(v: Version, kind: str) -> Version:
    if kind == "major":
        return Version(v.major + 1, 0, 0)
    if kind == "minor":
        return Version(v.major, v.minor + 1, 0)
    if kind == "patch":
        return Version(v.major, v.minor, v.patch + 1)
    raise ReleaseError(f"bump kind must be major|minor|patch, got {kind!r}")
