# Contributing

## Local setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip setuptools
python -m pip install -e .
```

## Run tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Build a distribution

```bash
python -m pip install -e ".[dev]"
python -m build
```

## Build a desktop bundle

```bash
python -m pip install -e ".[packaging]"
python packaging/build_app.py
```

Artifacts land in `dist/desktop/artifacts`. The desktop release workflow builds macOS, Windows, and Linux bundles on tags.

## Before publishing

- bump the version in `pyproject.toml`
- run tests
- build the package locally
