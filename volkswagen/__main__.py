"""Print Volkswagen tool entry points."""

from pathlib import Path
import sys

HELP = """Volkswagen Golf OBD2 tools (SH-C31G). Motorcycle work is separate.

  uv run python -m volkswagen.listen --list
  uv run python -m volkswagen.listen --seconds 10
  uv run python -m volkswagen.sweep --dry-run
  uv run python -m volkswagen.sweep --simulate
  uv run python -m volkswagen.poll --simulate
  uv run python -m volkswagen.log --simulate --seconds 5
  uv run python -m volkswagen.server --simulate

See volkswagen/README.md for wiring and live-car commands.
"""


def main():
    sys.stdout.write(HELP)
    readme = Path(__file__).with_name("README.md")
    if readme.exists():
        sys.stdout.write(f"\nDetails: {readme}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
