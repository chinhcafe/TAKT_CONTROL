"""`python -m tactmon.window_client` - opens the desktop window on a running backend."""

import sys

from .launcher import main

if __name__ == "__main__":
    sys.exit(main())
