#!/usr/bin/env python3
"""Apply the same .env settings to maintenance commands as application startup."""
import os
import sys
from manage import ROOT, environment

python = str(ROOT / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python'))
os.chdir(ROOT)
os.execve(python, [python, '-m', 'app.cli', *sys.argv[1:]], environment())
