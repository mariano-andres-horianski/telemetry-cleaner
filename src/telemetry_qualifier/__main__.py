"""Allow running the package via ``python -m telemetry_qualifier``."""

from telemetry_qualifier.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
