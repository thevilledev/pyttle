#!/usr/bin/env python3
"""Shadow build: check and test the Rust-dialect Rattle crates with rustc.

The crates are written in Rattle's Rust dialect (`#![dialect(Rust)]`), restricted to the subset that
ordinary Rust also accepts; an extension also compiles a small C shim (`csrc/`, built by `cc` from a
build script). Bootstrapping the Rattle compiler takes hours, so this tool mirrors the crates listed
in `rattle.toml` into a throwaway Cargo workspace under `build/shadow/` (target folder:
$SHADOW_TARGET_DIR, default build/shadow/target) and runs cargo there. Needs cargo, rustc (edition
2024; tested with 1.97) and a C compiler as `cc`. The real target is the Rattle compiler (see
`tools/rattle-build`); the shadow build is the quick one, and both must give the same answers.

    tools/shadow.py check                  # cargo check --workspace
    tools/shadow.py test logic             # cargo test -p logic
    tools/shadow.py build --release hello  # cargo build --release -p hello
    tools/shadow.py sync                   # only regenerate build/shadow

`--abi abi3t` does the same for the flavor abi3t (tools/flavors.py), in build/shadow-abi3t (or abi3t/ below
$SHADOW_TARGET_DIR). `--include DIR` names the folder of Python.h, by default that of the running Python.

The workspace is the nearest rattle.toml at or above the current folder, else this repository's.
Python extensions are normally built with `tools/pyext.py`, which calls this tool.

Source rewriting (`.rt` -> `.rs`), line based:

    #![dialect(Rust)]            removed
    <code>  // @rattle           line removed (code only the Rattle build needs)
    // @shadow: <code>           replaced by <code> (code only the rustc build needs)
    // @rattle-begin ... // @rattle-end    block removed
"""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

from flavors import ABI3, FLAVORS
from rattle_manifest import ManifestError, c_sources, closure, find_root, load

EDITION = "2024"

DIALECT = re.compile(r"^\s*#!\[dialect\(Rust\)\]\s*$")
SHADOW_LINE = re.compile(r"^(\s*)// @shadow: ?(.*)$")
RATTLE_LINE = re.compile(r"//\s*@rattle\s*$")


def rewrite(text):
    out = []
    skipping = False
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped == "// @rattle-begin":
            skipping = True
            out.append("")
            continue
        if stripped == "// @rattle-end":
            skipping = False
            out.append("")
            continue
        if skipping or DIALECT.match(line) or RATTLE_LINE.search(line):
            out.append("")  # keep line numbers aligned with the .rt file
            continue
        match = SHADOW_LINE.match(line)
        if match:
            out.append(match.group(1) + match.group(2))
            continue
        out.append(line)
    return "\n".join(out)


def write_if_changed(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text() == content:
        return
    path.write_text(content)


def python_config():
    import sysconfig

    return sysconfig.get_paths()["include"]


def sync(root, only=None, flavor=ABI3, include=None):
    """Mirrors the crates. With `only`, sources are refreshed just for that crate and its dependencies,
    so that concurrent runs on different crates leave each other's files alone."""
    crates = load(root)
    shadow = flavor.beside(root / "build" / "shadow")
    c_flags = "".join(f'"{flag}", ' for flag in ["-c", "-O2", "-fPIC", *flavor.defines, "-I", str(include or python_config())])
    refreshed = set(closure(crates, only)) if only else set(crates)
    members = []
    for name, spec in crates.items():
        source = root / spec["path"]
        kind = spec.get("kind", "lib")
        target = shadow / name
        members.append(name)
        expected = set()

        if name in refreshed or not (target / "src").exists():
            for file in sorted((source / "src").rglob("*")):
                if file.suffix not in (".rt", ".rs"):
                    continue
                relative = file.relative_to(source / "src").with_suffix(".rs")
                expected.add(target / "src" / relative)
                write_if_changed(target / "src" / relative, rewrite(file.read_text()))
            if (target / "src").exists():
                for stale in (target / "src").rglob("*.rs"):
                    if stale not in expected:
                        stale.unlink()
            root_name = "main.rs" if kind == "bin" else "lib.rs"
            if not (target / "src" / root_name).exists():
                write_if_changed(target / "src" / root_name, "fn main() {}\n" if kind == "bin" else "")

        deps = "".join(f'{dep} = {{ path = "../{dep}" }}\n' for dep in spec.get("deps", []))
        manifest = f'[package]\nname = "{name}"\nversion = "0.0.0"\nedition = "{EDITION}"\npublish = false\n'
        manifest += f'license = "{spec["license"]}"\n\n' if "license" in spec else "\n"
        if kind == "bin":
            manifest += f'[[bin]]\nname = "{name}"\npath = "src/main.rs"\n\n'
        elif kind == "pyext":
            manifest += '[lib]\npath = "src/lib.rs"\ncrate-type = ["cdylib", "rlib"]\n\n'
        else:
            manifest += '[lib]\npath = "src/lib.rs"\n\n'
        manifest += f"[dependencies]\n{deps}"
        manifest += "\n[features]\n" + ("" if flavor.default else f'default = ["{flavor.name}"]\n') + "abi3t = []\n"
        manifest += "\n[lints.rust]\nunused = \"allow\"\n"

        shims = c_sources(root, crates, name) if kind == "pyext" else []
        if shims:
            sources = ", ".join(f'"{shim.as_posix()}"' for shim in shims)
            build_rs = f"""use std::process::Command;
fn main() {{
    let out = std::env::var("OUT_DIR").unwrap();
    let sources = [{sources}];
    let mut objects = Vec::new();
    for (index, source) in sources.iter().enumerate() {{
        println!("cargo:rerun-if-changed={{source}}");
        let object = format!("{{out}}/csrc{{index}}.o");
        let status = Command::new("cc")
            .args([{c_flags}source, "-o", &object])
            .status()
            .expect("cc");
        assert!(status.success(), "cc failed on {{source}}");
        objects.push(object);
    }}
    let archive = format!("{{out}}/libcsrc.a");
    let _ = std::fs::remove_file(&archive);
    let status = Command::new("ar").arg("crs").arg(&archive).args(&objects).status().expect("ar");
    assert!(status.success());
    println!("cargo:rustc-link-search=native={{out}}");
    println!("cargo:rustc-link-lib=static:+whole-archive=csrc");
}}
"""
            write_if_changed(target / "build.rs", build_rs)
            manifest = manifest.replace('edition = "' + EDITION + '"\n', 'edition = "' + EDITION + '"\nbuild = "build.rs"\n')
        write_if_changed(target / "Cargo.toml", manifest)

    workspace = "[workspace]\nresolver = \"3\"\nmembers = [\n" + "".join(f'    "{m}",\n' for m in members) + "]\n\n"
    workspace += "[profile.dev]\nopt-level = 1\noverflow-checks = true\n\n"
    workspace += "[profile.release]\noverflow-checks = true\ndebug-assertions = false\npanic = \"abort\"\n"
    write_if_changed(shadow / "Cargo.toml", workspace)
    return shadow


def main():
    parser = argparse.ArgumentParser(description="rustc shadow build of the Rust-dialect Rattle crates")
    parser.add_argument("command", choices=["sync", "check", "build", "test", "run", "clippy"])
    parser.add_argument("--release", action="store_true")
    parser.add_argument("--abi", choices=list(FLAVORS), default=ABI3.name)
    parser.add_argument("--include", help="the folder of Python.h (default: that of this Python)")
    parser.add_argument("crate", nargs="?")
    parser.add_argument("rest", nargs="*", help="arguments passed on to cargo (after --)")
    args, unknown = parser.parse_known_intermixed_args()
    args.rest = unknown + args.rest

    try:
        flavor = FLAVORS[args.abi]
        shadow = sync(find_root(), args.crate, flavor, args.include)
    except ManifestError as error:
        sys.exit(f"shadow: error: {error}")
    if args.command == "sync":
        return 0

    command = ["cargo", args.command, "--manifest-path", str(shadow / "Cargo.toml")]
    if args.release:
        command.append("--release")
    command += ["-p", args.crate] if args.crate else (["--workspace"] if args.command != "run" else [])
    command += args.rest
    # SHADOW_TARGET_DIR gives a concurrent run its own target folder, so that it doesn't wait on cargo's lock.
    chosen = os.environ.get("SHADOW_TARGET_DIR")
    env = dict(os.environ, CARGO_TARGET_DIR=str(flavor.below(chosen) if chosen else shadow / "target"))
    return subprocess.call(command, env=env)


if __name__ == "__main__":
    sys.exit(main())
