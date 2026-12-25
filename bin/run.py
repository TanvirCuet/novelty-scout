"""Entry point that works from the plugin folder on any OS (no PYTHONPATH needed)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from novelty_scout.cli import main  # noqa: E402

main()
