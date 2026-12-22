#!/bin/sh
# Makes the folder RATTLE_STD names: the Rattle standard library, compiled, for tools/rattle-build and
# tools/pyext.py --backend rattle.
#
#   sh tools/rattle-std.sh RATTLE_CHECKOUT OUT_DIR    collect the library of a Rattle checkout in OUT_DIR
#   sh tools/rattle-std.sh --check DIR                 check that DIR holds every file (exit 1 if not)
#   sh tools/rattle-std.sh --licenses RATTLE_CHECKOUT DIR    only copy the library's license texts to DIR/licenses
#
# RATTLE_CHECKOUT is a clone of https://github.com/anthropics/rattle (its top folder, or the `rattle` folder in
# it) in which the compiler has been bootstrapped, so that build/rattle exists (upstream README, "Building from
# source"). tools/rattle-build wants, for each of the seven library crates C, C.rti (interface), C.rtc (codegen
# interface), C.rtb (bodies), C.rtg (exports) and C.rts (object): 35 files side by side in one folder.
#
# The bootstrap leaves all but the exports in build/stage5, under longer names. If they are there, they are copied,
# and `rattle export` makes the exports; this takes seconds. Otherwise the library is built with Bazel, as in the
# upstream README section "Building without proofs":
#
#   bazel build --output_groups=code //library/{core,os,access,heap,global,alloc,std}
#
# which leaves bazel-bin/library/C/C.{rti,rtc,rtb,rtg,rts} (the .rts is a link, so it is copied with -L). That needs
# Bazelisk installed as `bazel` (or BAZEL=command) and what the upstream README lists for Bazel builds. The Bazel
# way has only been tested with a stand-in for `bazel`; the first way made the library this repository is tested with.
#
# The license texts and notices of the library go to OUT_DIR/licenses: a module contains the library, so a wheel of it has
# to have them (docs/packaging.md).
set -eu

LIBS="core os access heap global alloc std"
EXTS="rti rtc rtb rtg rts"

usage() {
    sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//' >&2
    exit 2
}

check() {
    dir=$1
    missing=0
    for c in $LIBS; do
        for e in $EXTS; do
            if [ ! -f "$dir/$c.$e" ] || [ ! -s "$dir/$c.$e" ]; then
                echo "rattle-std: missing or empty: $dir/$c.$e" >&2
                missing=$((missing + 1))
            fi
        done
    done
    if [ "$missing" -ne 0 ]; then
        echo "rattle-std: $dir is not a complete standard library ($missing of 35 files missing)" >&2
        return 1
    fi
    echo "rattle-std: $dir has all 35 files of the seven library crates"
}

# module_of CHECKOUT: the folder with MODULE.bazel in it
module_of() {
    if [ -f "$1/MODULE.bazel" ]; then
        (cd "$1" && pwd)
    elif [ -f "$1/rattle/MODULE.bazel" ]; then
        (cd "$1/rattle" && pwd)
    else
        echo "rattle-std: $1 is not a Rattle checkout (no MODULE.bazel in it or in its rattle/ folder)" >&2
        exit 1
    fi
}

# licenses MODULE DIR: the texts keep the places that they have in the repository, since its notices name those
licenses() {
    if [ ! -f "$1/../NOTICE" ] || [ ! -f "$1/NOTICE" ]; then
        echo "rattle-std: there are no notices in $1, so $2 gets no license texts" >&2
        return 0
    fi
    rm -rf "$2/licenses"
    mkdir -p "$2/licenses"
    texts=$(cd "$2/licenses" && pwd)
    (cd "$1/.." && r=$(basename "$1") && find LICENSE NOTICE "$r/LICENSE" "$r/NOTICE" "$r/library" -type f \
        \( -name 'LICENSE*' -o -name 'UNLICENSE*' -o -name 'COPYING*' -o -name 'COPYRIGHT*' -o -name 'NOTICE*' \) \
        -exec cp --parents -t "$texts" {} +)
    echo "rattle-std: $texts has $(find "$texts" -type f | wc -l) license texts and notices" >&2
}

[ $# -ge 1 ] || usage
case "$1" in
    -h|--help) usage ;;
    --check)
        [ $# -eq 2 ] || usage
        check "$2"
        exit $? ;;
    --licenses)
        [ $# -eq 3 ] || usage
        module=$(module_of "$2")
        licenses "$module" "$3"
        exit $? ;;
esac
[ $# -eq 2 ] || usage

checkout=$1
out=$2
module=$(module_of "$checkout")
if [ ! -x "$module/build/rattle" ]; then
    echo "rattle-std: no compiler at $module/build/rattle: bootstrap it first (upstream README, \"Building from source\")" >&2
    exit 1
fi

mkdir -p "$out"
stage=$module/build/stage5
bootstrapped=yes
for c in $LIBS; do
    for e in interface codegen-interface bodies object; do
        [ -f "$stage/$c.$e" ] || bootstrapped=no
    done
done

if [ "$bootstrapped" = yes ]; then
    echo "rattle-std: collecting the library that the bootstrap left in $stage" >&2
    for c in $LIBS; do
        for pair in rti:interface rtc:codegen-interface rtb:bodies rts:object; do
            rm -f "$out/$c.${pair%%:*}"
            cp -L "$stage/$c.${pair#*:}" "$out/$c.${pair%%:*}"
            chmod u+w "$out/$c.${pair%%:*}"
        done
        rm -f "$out/$c.rtg"
        "$module/build/rattle" export --crate-name "$c" --output "$out/$c.rtg" "$out/$c.rtb"
    done
else
    targets=""
    for c in $LIBS; do
        targets="$targets //library/$c"
    done
    echo "rattle-std: building the library in $module" >&2
    # shellcheck disable=SC2086 # the targets are separate words
    (cd "$module" && ${BAZEL:-bazel} build --output_groups=code $targets)
    for c in $LIBS; do
        for e in $EXTS; do
            src=$module/bazel-bin/library/$c/$c.$e
            if [ ! -e "$src" ]; then
                echo "rattle-std: the build left no $src" >&2
                exit 1
            fi
            rm -f "$out/$c.$e"
            cp -L "$src" "$out/$c.$e"
            chmod u+w "$out/$c.$e"
        done
    done
fi
licenses "$module" "$out"
check "$out"
echo "export RATTLE=$module/build/rattle RATTLE_STD=$(cd "$out" && pwd)"
