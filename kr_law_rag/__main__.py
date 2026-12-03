"""Module entry point (`python3 -m kr_law_rag ...`)."""
from __future__ import annotations

import sys
from kr_law_rag.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
