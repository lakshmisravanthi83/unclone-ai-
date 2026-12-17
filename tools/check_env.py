"""Check your .env file for mistakes, without printing any secrets.

    python tools/check_env.py            # checks .env in the current folder
    python tools/check_env.py other.env
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.envcheck import check_env_file, format_report  # noqa: E402


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else ".env"
    report = check_env_file(path)
    print(format_report(report))
    sys.exit(1 if report.problems else 0)


if __name__ == "__main__":
    main()
