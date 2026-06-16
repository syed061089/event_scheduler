#!/usr/bin/env python
import os
import sys
from pathlib import Path

if __name__ == '__main__':
    # Ensure the virtualenv site-packages is preferred so installed packages
    # are imported instead of local files with the same names (helps avoid
    # accidental shadowing of packages like 'celery'). Then ensure project
    # root is on sys.path so sibling apps (like `events`) are importable.
    venv_site = None
    try:
        venv_site = str(Path(sys.prefix) / 'Lib' / 'site-packages')
    except Exception:
        venv_site = None
    if venv_site and venv_site not in sys.path:
        sys.path.insert(0, venv_site)

    project_root = str(Path(__file__).resolve().parent.parent)
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'event_management_project.settings')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError("Couldn't import Django. Are you sure it's installed and available on your PYTHONPATH?") from exc
    execute_from_command_line(sys.argv)
