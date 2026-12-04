"""Report which features are configured, without printing any secret values.

Usage: uv run python scripts/check_config.py
Exit code 0 when the configuration is valid (even if some features are disabled),
1 when a configured value is invalid.
"""

import sys

from app.core.config import load_settings
from app.core.exceptions import ConfigurationError


def main() -> int:
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    for feature, enabled in settings.features.items():
        sys.stdout.write(f"{feature.value:<14} {'configured' if enabled else 'NOT configured'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
