import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from groktalk.analyze import analyze
from groktalk.cli import converse, main

__all__ = ["analyze", "converse"]


if __name__ == "__main__":
    raise SystemExit(main())
