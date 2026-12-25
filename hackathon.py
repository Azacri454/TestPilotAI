"""Start the presentation workspace with the project's Windows environment."""

import os
from pathlib import Path
import subprocess
import sys


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    python = root / ".venv" / "Scripts" / "python.exe"
    env = dict(os.environ, TESTPILOT_PORT="8095", TESTPILOT_DEMO_PORT="8096",
               TESTPILOT_DATA=str(root / ".testpilot" / "hackathon"))
    if (root / ".browsers").is_dir():
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(root / ".browsers")
    sys.exit(subprocess.call([str(python) if python.is_file() else sys.executable, "-m", "testpilot.ui"],
                             cwd=root, env=env))
