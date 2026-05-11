"""Shared pytest fixtures for second_brain tests."""

import sys
from pathlib import Path

# Ensure second_brain/ is on sys.path so tests can `import briefing` etc.
SECOND_BRAIN = Path(__file__).resolve().parent.parent
if str(SECOND_BRAIN) not in sys.path:
    sys.path.insert(0, str(SECOND_BRAIN))
