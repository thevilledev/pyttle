#!/bin/sh
# Every check of the repository: lint, macro sizes, the tests of the tools and the documentation, the test extension
# and the examples, and wheels (about 1.5 minutes for each backend).
#
#   sh tools/check.sh [shadow] [rattle]    default: shadow, and rattle if $RATTLE and $RATTLE_STD are set
#
# PYTHON names the interpreter (default python3); it needs pytest, and numpy for the array tests. The documentation is
# always tested on every backend there is. PYTHONS lists further interpreters for the extensions, for example
# PYTHONS="python3.11 python3.14 python3.15t"; a free-threaded one gets the flavor abi3t. The documentation is tested in that
# flavor too if there is a python3.15t ($PYTHON_ABI3T names another).
set -eu
cd "$(dirname "$0")/.."
python=${PYTHON:-python3}
if [ $# -eq 0 ]; then
    set -- shadow
    if [ -n "${RATTLE:-}" ] && [ -n "${RATTLE_STD:-}" ]; then set -- shadow rattle; fi
fi
interpreters=""
if [ -n "${PYTHONS:-}" ]; then
    interpreters="--python $python"
    for other in $PYTHONS; do interpreters="$interpreters --python $other"; done
fi

set -x
"$python" tools/lint_rt.py crates examples
"$python" tools/pyext.py check-macros pydemo examples >/dev/null
"$python" -m pytest -q
for backend in "$@"; do
    "$python" tools/pyext.py test pydemo examples --backend "$backend" $interpreters
done
PACKAGING_BACKENDS="$*" "$python" -m pytest -q tests/packaging
