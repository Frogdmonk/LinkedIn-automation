"""Guards for the "never commit secrets" rule (CLAUDE.md §19, plan.md §14)."""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SECRET_PATHS = (".env", ".env.local", ".env.production", ".streamlit/secrets.toml")


def _git() -> str:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git executable not available")
    return git


def _is_ignored(relative_path: str) -> bool:
    # Fixed argv with a constant path; no untrusted input reaches the subprocess.
    result = subprocess.run(  # noqa: S603
        [_git(), "check-ignore", "--quiet", relative_path],
        cwd=REPO_ROOT,
        check=False,
    )
    return result.returncode == 0


@pytest.mark.unit
@pytest.mark.parametrize("secret_path", SECRET_PATHS)
def test_secret_files_are_git_ignored(secret_path: str) -> None:
    assert _is_ignored(secret_path), f"{secret_path} must be listed in .gitignore"


@pytest.mark.unit
def test_env_example_is_not_ignored() -> None:
    assert not _is_ignored(".env.example")
