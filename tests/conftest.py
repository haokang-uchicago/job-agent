import sys
from pathlib import Path

# make the repo root importable (agent/, db/, ...) without installing the project
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
