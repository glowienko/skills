#!/usr/bin/env python3
"""Generated Claude Code post-edit hook wrapper (delegates to gate_hook.py)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate_hook  # noqa: E402

if __name__ == "__main__":
    sys.exit(gate_hook.main(["--event", "post-edit", "--format", "claude"]))
