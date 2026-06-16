"""Developer helper: prevent local-file shadowing of the installed
`celery` package during development.

This file exists only to avoid a common Windows/IDE problem where a stray
`celery.py` in the repo root shadows the installed package. We attempt to
load the installed celery package from site-packages and execute it under the
canonical module name 'celery' so that imports like `from celery import
shared_task` work as expected. The file is intentionally small and defensive.
"""

import sys
import os
import importlib.util


def _load_celery_from_site_packages():
    # If celery already loaded and is not this file, nothing to do.
    mod = sys.modules.get('celery')
    if mod is not None and getattr(mod, '__file__', None) != __file__:
        return mod

    # Look for a celery package under site-packages entries and execute it
    # under the canonical name 'celery' so internal relative imports work.
    for p in sys.path:
        if not p:
            continue
        base = os.path.basename(p).lower()
        if base.endswith('site-packages') and os.path.isdir(p):
            candidate = os.path.join(p, 'celery', '__init__.py')
            if os.path.exists(candidate):
                spec = importlib.util.spec_from_file_location('celery', candidate)
                module = importlib.util.module_from_spec(spec)
                # ensure the name is in sys.modules before executing so
                # celery's internal relative imports succeed
                sys.modules['celery'] = module
                spec.loader.exec_module(module)
                return module

    # As a fallback, try a regular import (will raise if not installed)
    return __import__('celery')


# Ensure installed celery is loaded under the name 'celery'
_load_celery_from_site_packages()
