"""Test konsistensi metadata packaging dan dependency deployment."""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _project_dependencies() -> list[str]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dependencies = data.get("project", {}).get("dependencies")
    assert dependencies is not None, "pyproject.toml harus memakai [project] (PEP 621)"
    return list(dependencies)


def _requirements() -> list[str]:
    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    return [
        line.strip()
        for line in lines
        if line.strip() and not line.lstrip().startswith("#")
    ]


def test_requirements_txt_matches_project_dependencies() -> None:
    assert set(_requirements()) == set(_project_dependencies())


def test_requirements_txt_has_no_duplicates() -> None:
    requirements = _requirements()
    assert len(requirements) == len(set(requirements))
