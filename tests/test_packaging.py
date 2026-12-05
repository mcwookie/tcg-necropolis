"""The Docker image installs the package (pip install .), so files the app
serves must be listed in pyproject's package-data or they are left out."""

import tomllib
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent


def _shipped(rel: str, globs: list[str]) -> bool:
    path = PurePosixPath(rel)
    return any(len(path.parts) == len(PurePosixPath(g).parts) and path.match(g) for g in globs)


def test_static_files_and_templates_are_package_data():
    globs = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]["tcgnecro"]
    pkg = ROOT / "tcgnecro"
    missing = [str(p.relative_to(pkg)) for sub in ("static", "templates", "deckbuilder/templates")
               for p in (pkg / sub).rglob("*") if p.is_file() and not p.name.startswith(".")
               and not _shipped(p.relative_to(pkg).as_posix(), globs)]
    assert not missing, f"not in package-data: {missing[:5]}"
