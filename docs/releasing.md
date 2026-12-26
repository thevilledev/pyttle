# Releasing pyttle on PyPI

## One-time setup

Create a [GitHub environment](https://github.com/thevilledev/pyttle/settings/environments)
named `pypi` and restrict deployments to tags matching `v*`. On your
[PyPI publishing page](https://pypi.org/manage/account/publishing/), add a pending
GitHub publisher with these values.

| Field | Value |
| --- | --- |
| PyPI project | `pyttle` |
| Owner | `thevilledev` |
| Repository | `pyttle` |
| Workflow filename | `release.yml` |
| Environment | `pypi` |

PyPI creates the project on the first successful upload. GitHub Actions authenticates
with OpenID Connect, so you can leave repository secrets empty.

## Publish a release

Keep the version in `pyproject.toml` and `python/pyttle/__init__.py` in sync.
The PyPI page uses `python/README.md`. The distribution includes the framework sources,
tools, LICENSE and NOTICE, so publishing it makes those files public even from a private repository.

Run **Actions → Release → Run workflow** to test the build and review the
`distributions` artifact. Manual runs and pull requests only build and check.

To publish, [create a GitHub Release](https://github.com/thevilledev/pyttle/releases/new)
from the intended commit with a tag matching `v` plus the package version, such as
`v0.1.0`. Click **Publish release**. This also publishes releases marked as prereleases
to the production PyPI index. Pushing a tag alone does not start the workflow.

The [workflow](../.github/workflows/release.yml) checks the tag, runs the package
tests, builds and checks both archives, then builds and imports a sample extension.
Only the publish job can request an identity token. It uploads the checked archives.

PyPI [does not allow reusing a distribution filename](https://pypi.org/help/#file-name-reuse).
Use a new version for corrections.

## Reproduce the checks locally

Start in a clean checkout on x86-64 Linux with the [build prerequisites](building.md).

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
