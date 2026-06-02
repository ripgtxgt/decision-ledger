"""Allow `python -m decision_ledger ...` by delegating to cli.__main__."""
from .cli.__main__ import main

if __name__ == "__main__":
    import sys
    sys.exit(main())
