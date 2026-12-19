"""``python -m tokenscope`` is the same program as ``tokenscope``."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
