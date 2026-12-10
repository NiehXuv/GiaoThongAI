#!/usr/bin/env python3
"""Launcher cho lớp trực quan hóa 3D (Three.js Digital Twin) — không sửa đổi mo_phong_v11."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from backend.server import main

if __name__ == "__main__":
    main()
