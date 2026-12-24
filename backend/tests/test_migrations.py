import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

from audioarr.db.base import Base
from audioarr.db.migrate import (
    MIGRATIONS_DIR,
    UnknownRevisionError,
    alembic_config,
    current_revision,
    head_revision,
    upgrade_database,
)


def test_migrations_have_a_single_head() -> None:
    # Two heads mean two branches added migrations in parallel. Rebase one onto the other.
    assert len(ScriptDirectory(str(MIGRATIONS_DIR)).get_heads()) == 1


def test_fresh_database_is_migrated_to_head_without_backup(tmp_path: Path) -> None:
    database = tmp_path / "config" / "audioarr.db"

    result = upgrade_database(database, tmp_path / "backups")

    assert result.previous_revision is None
    assert result.backup_path is None
    assert current_revision(database) == head_revision()
    assert not (tmp_path / "backups").exists()


def test_nobody_else_can_read_the_database(tmp_path: Path) -> None:
    database = tmp_path / "audioarr.db"
    upgrade_database(database, tmp_path / "backups")
    assert database.stat().st_mode & 0o777 == 0o600

    database.chmod(0o644)  # as versions before 0.17.0 left it
    upgrade_database(database, tmp_path / "backups")
    assert database.stat().st_mode & 0o777 == 0o600


def test_up_to_date_database_is_left_alone(tmp_path: Path) -> None:
    database = tmp_path / "audioarr.db"
    upgrade_database(database, tmp_path / "backups")

    result = upgrade_database(database, tmp_path / "backups")

    assert result.previous_revision == head_revision()
    assert result.backup_path is None


def test_outdated_database_is_backed_up_before_migration(tmp_path: Path) -> None:
    database = tmp_path / "audioarr.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.execute("INSERT INTO alembic_version VALUES ('0000')")
        connection.execute("CREATE TABLE precious (value TEXT)")
        connection.execute("INSERT INTO precious VALUES ('keep me')")
        connection.commit()

    # Revision "0000" is unknown (as if a newer version wrote it), so the upgrade fails. The
    # backup must exist anyway, because it is taken before anything is changed.
    with pytest.raises(UnknownRevisionError, match="newer version"):
        upgrade_database(database, tmp_path / "backups")

    backups = list((tmp_path / "backups").glob("audioarr-*.db"))
    assert len(backups) == 1
    with closing(sqlite3.connect(backups[0])) as connection:
        assert connection.execute("SELECT value FROM precious").fetchall() == [("keep me",)]


def test_migrations_create_exactly_what_the_models_describe(tmp_path: Path) -> None:
    # A model change without a migration (or the other way round) shows up here as a diff.
    database = tmp_path / "audioarr.db"
    upgrade_database(database, tmp_path / "backups")

    engine = create_engine(f"sqlite:///{database}")
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(connection, opts={"compare_type": True})
            assert compare_metadata(context, Base.metadata) == []
    finally:
        engine.dispose()


def test_migrations_can_be_rolled_back_and_applied_again(tmp_path: Path) -> None:
    database = tmp_path / "audioarr.db"
    upgrade_database(database, tmp_path / "backups")

    command.downgrade(alembic_config(database), "0001")

    engine = create_engine(f"sqlite:///{database}")
    try:
        assert inspect(engine).get_table_names() == ["alembic_version"]
    finally:
        engine.dispose()

    upgrade_database(database, tmp_path / "backups")
    assert current_revision(database) == head_revision()


def test_0038_keeps_the_watchlist_and_starts_the_badge_now(tmp_path: Path) -> None:
    database = tmp_path / "audioarr.db"
    command.upgrade(alembic_config(database), "0037")
    with closing(sqlite3.connect(database)) as connection:
        connection.execute(
            "INSERT INTO users (id, login, role, abs_link_manual, skip_approval, last_login_at,"
            " created_at, updated_at) VALUES (1, 'anna', 'user', 0, 0, '2026-11-20 08:00:00',"
            " '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        )
        connection.execute(
            "INSERT INTO users (id, login, role, abs_link_manual, skip_approval, created_at,"
            " updated_at) VALUES (2, 'ben', 'user', 0, 0, '2026-01-01 00:00:00',"
            " '2026-01-01 00:00:00')"
        )
        connection.execute(
            "INSERT INTO watchlist_items (id, user_id, book_id, created_at, updated_at)"
            " VALUES (1, 1, 1, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        )
        connection.commit()

    upgrade_database(database, tmp_path / "backups")

    with closing(sqlite3.connect(database)) as connection:
        users = connection.execute(
            "SELECT login, mine_seen_at IS NOT NULL, recap_seen_at FROM users ORDER BY id"
        ).fetchall()
        flags = connection.execute("SELECT request_on_release FROM watchlist_items").fetchall()
    # Everyone's badge starts at 0; the recap starts at the last login.
    assert users == [("anna", 1, "2026-11-20 08:00:00"), ("ben", 1, None)]
    # Entries from before keep asking for their book on its release day.
    assert flags == [(1,)]


def test_0038_never_hands_out_a_history_id_twice(tmp_path: Path) -> None:
    database = tmp_path / "audioarr.db"
    command.upgrade(alembic_config(database), "0037")
    insert = (
        "INSERT INTO history (occurred_at, event_type, actor, data)"
        " VALUES ('2026-11-20 08:00:00', 'wish.created', 'system', '{}')"
    )
    with closing(sqlite3.connect(database)) as connection:
        for _ in range(3):
            connection.execute(insert)
        connection.commit()

    upgrade_database(database, tmp_path / "backups")

    with closing(sqlite3.connect(database)) as connection:
        assert [row[0] for row in connection.execute("SELECT id FROM history")] == [1, 2, 3]
        # A request taken back deletes its events, the newest ones.
        connection.execute("DELETE FROM history WHERE id = 3")
        connection.execute(insert)
        connection.commit()
        ids = [row[0] for row in connection.execute("SELECT id FROM history ORDER BY id")]
    # The notifications and the live events have read up to 3 already.
    assert ids == [1, 2, 4]


def test_0044_counts_finished_ebooks_as_told(tmp_path: Path) -> None:
    database = tmp_path / "audioarr.db"
    command.upgrade(alembic_config(database), "0043")
    insert = (
        "INSERT INTO ebook_requests (id, title, authors, language, status, done_at, created_at,"
        " updated_at) VALUES (?, 'x', '[]', 'de', ?, ?, '2026-12-01 00:00:00',"
        " '2026-12-01 00:00:00')"
    )
    with closing(sqlite3.connect(database)) as connection:
        connection.execute(insert, (1, "done", "2026-12-02 08:00:00"))
        connection.execute(insert, (2, "searching", None))
        connection.commit()

    command.upgrade(alembic_config(database), "0044")

    with closing(sqlite3.connect(database)) as connection:
        rows = connection.execute("SELECT id, ready_at FROM ebook_requests ORDER BY id").fetchall()
    assert rows == [(1, "2026-12-02 08:00:00"), (2, None)]


def _setting(connection: sqlite3.Connection, key: str, value: str) -> None:
    connection.execute(
        "INSERT INTO settings (key, value, is_secret, updated_at)"
        " VALUES (?, ?, 0, '2026-12-01 00:00:00')",
        (key, value),
    )


def _settings(connection: sqlite3.Connection) -> dict[str, str]:
    return dict(connection.execute("SELECT key, value FROM settings").fetchall())


def test_0045_carries_the_choice_of_messages_over_to_every_channel(tmp_path: Path) -> None:
    database = tmp_path / "audioarr.db"
    command.upgrade(alembic_config(database), "0044")
    with closing(sqlite3.connect(database)) as connection:
        _setting(connection, "notifications.on_attention", "false")
        _setting(connection, "notifications.on_activity", "true")
        _setting(connection, "notifications.on_error", "true")
        _setting(connection, "notifications.link_url", '"https://audioarr.example.org"')
        connection.commit()

    upgrade_database(database, tmp_path / "backups")

    with closing(sqlite3.connect(database)) as connection:
        stored = _settings(connection)
    groups = '["available", "service", "error", "activity", "summary"]'
    assert stored == {
        "notifications.link_url": '"https://audioarr.example.org"',
        **{f"{channel}.groups": groups for channel in ("email", "matrix", "ntfy", "webhook")},
    }


def test_0045_leaves_an_untouched_choice_to_the_defaults(tmp_path: Path) -> None:
    database = tmp_path / "audioarr.db"
    command.upgrade(alembic_config(database), "0044")
    with closing(sqlite3.connect(database)) as connection:
        _setting(connection, "notifications.on_available", "true")
        _setting(connection, "notifications.on_activity", "false")
        connection.commit()

    upgrade_database(database, tmp_path / "backups")

    with closing(sqlite3.connect(database)) as connection:
        assert _settings(connection) == {}
