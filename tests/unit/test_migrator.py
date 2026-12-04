from pathlib import Path

import pytest

from app.core.exceptions import MigrationError
from app.database.migrator import MIGRATIONS_DIR, Migration, discover_migrations, plan_migrations

pytestmark = pytest.mark.unit


def migration(version: str, sql: str = "select 1;") -> Migration:
    return Migration(version=version, name=f"{version}_test", sql=sql)


class TestDiscover:
    def test_loads_files_in_version_order(self, tmp_path: Path) -> None:
        (tmp_path / "0002_second.sql").write_text("select 2;")
        (tmp_path / "0001_first.sql").write_text("select 1;")
        found = discover_migrations(tmp_path)
        assert [m.name for m in found] == ["0001_first", "0002_second"]
        assert found[0].sql == "select 1;"

    @pytest.mark.parametrize(
        "bad", ["1_short.sql", "0001-dash.sql", "0001_Upper.sql", "abcd_x.sql"]
    )
    def test_rejects_invalid_filenames(self, tmp_path: Path, bad: str) -> None:
        (tmp_path / bad).write_text("select 1;")
        with pytest.raises(MigrationError, match="Invalid migration filename"):
            discover_migrations(tmp_path)

    def test_rejects_duplicate_versions(self, tmp_path: Path) -> None:
        (tmp_path / "0001_a.sql").write_text("select 1;")
        (tmp_path / "0001_b.sql").write_text("select 2;")
        with pytest.raises(MigrationError, match="share a version"):
            discover_migrations(tmp_path)

    def test_repository_migrations_are_valid(self) -> None:
        found = discover_migrations(MIGRATIONS_DIR)
        assert found[0].name == "0001_initial_schema"


class TestPlan:
    def test_everything_pending_on_fresh_database(self) -> None:
        available = [migration("0001"), migration("0002")]
        assert plan_migrations(available, {}) == available

    def test_only_unapplied_are_pending(self) -> None:
        first, second = migration("0001"), migration("0002")
        assert plan_migrations([first, second], {"0001": first.checksum}) == [second]

    def test_nothing_pending_when_up_to_date(self) -> None:
        first = migration("0001")
        assert plan_migrations([first], {"0001": first.checksum}) == []

    def test_modified_applied_migration_is_rejected(self) -> None:
        original = migration("0001", "create table a ();")
        edited = migration("0001", "create table a (id int);")
        with pytest.raises(MigrationError, match="modified after being applied"):
            plan_migrations([edited], {"0001": original.checksum})

    def test_applied_migration_missing_from_repo_is_rejected(self) -> None:
        with pytest.raises(MigrationError, match="missing from the repository"):
            plan_migrations([migration("0002")], {"0001": "abc"})

    def test_new_migration_numbered_behind_applied_is_rejected(self) -> None:
        first, late = migration("0001"), migration("0003")
        inserted = migration("0002")
        applied = {"0001": first.checksum, "0003": late.checksum}
        with pytest.raises(MigrationError, match="numbered below"):
            plan_migrations([first, inserted, late], applied)

    def test_checksum_is_stable_sha256(self) -> None:
        assert migration("0001", "x").checksum == migration("0001", "x").checksum
        assert len(migration("0001").checksum) == 64
