"""``python -m pymecari``: same as the ``pymecari`` command."""

import sys

from .cli import main

sys.exit(main())
