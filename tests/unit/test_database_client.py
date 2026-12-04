import pytest

from app.core.exceptions import DatabaseUnavailableError
from app.database.client import connect_postgres

pytestmark = pytest.mark.unit

PASSWORD_FRAGMENT = "Sup3rS3cr3t"  # noqa: S105 - fake value to prove it is not leaked


@pytest.mark.parametrize(
    "dsn",
    [
        # Invalid percent-escape: libpq's error message echoes the password fragment.
        f"postgresql://user:{PASSWORD_FRAGMENT}%-G+@127.0.0.1:1/db",
        # Connection refused on a closed local port.
        f"postgresql://user:{PASSWORD_FRAGMENT}@127.0.0.1:1/db",
    ],
)
def test_connection_errors_never_leak_driver_messages(dsn: str) -> None:
    with pytest.raises(DatabaseUnavailableError) as excinfo:
        connect_postgres(dsn)
    message = str(excinfo.value)
    assert PASSWORD_FRAGMENT not in message
    assert message.startswith("Could not connect to Postgres:")
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True
