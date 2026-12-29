"""Shared setup for the tests: loads scripts/*.py with a fixed copy of config.json.

The tests use tests/fixtures/config.json, so editing your real config.json (skills, states, resumes)
never breaks them. test_config.py checks your real config.json separately.
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
os.environ["JOBS_CONFIG"] = os.path.join(HERE, "fixtures", "config.json")


def load(name):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "scripts", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()
