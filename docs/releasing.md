# Releasing pyttle on PyPI

Start in a clean checkout on x86-64 Linux with the [build prerequisites](building.md).
Keep the version in `pyproject.toml` and `python/pyttle/__init__.py` in sync.
The PyPI page uses `python/README.md`. The distribution includes the framework sources,
tools, LICENSE and NOTICE, so publishing it makes those files public even from a private repository.

## Build and check

Use a fresh output directory for each release. The default build creates the source
archive first and builds the wheel from it.

```sh
python3 -m venv build/release-env
. build/release-env/bin/activate
python -m pip install build twine pytest
python -m pytest tests/tools/test_package.py
python -m build -o build/release
python -m twine check --strict build/release/*
```

Check that pip can build a generated project using the packaged backend in isolation.
The subshell keeps the offline settings local to this check.

```sh
(
  set -e
  export PIP_NO_INDEX=1 PIP_FIND_LINKS="$PWD/build/release"
  python -m venv build/from-wheel
  . build/from-wheel/bin/activate
  python -m pip install pyttle
  pyttle new build/fastmath
  cd build/fastmath
  python -m pip install .
  python -I -c 'import fastmath; assert fastmath.greet("Rattle") == "Hello, Rattle!"'
)
```

## Publish

Review the two archives in `build/release/`. TestPyPI and PyPI use separate accounts
and API tokens. Run the first command to stage a test release. Run the second only
when ready to publish the same files publicly. Twine prompts for credentials.

```sh
python -m twine upload --repository testpypi build/release/*
python -m twine upload --repository pypi build/release/*
```

PyPI [does not allow reusing a distribution filename](https://pypi.org/help/#file-name-reuse).
Use a new version for corrections.
