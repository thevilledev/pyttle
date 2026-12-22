#!/usr/bin/env python3
"""Lint for the Rattle crates: the rules of the language subset that both compilers accept (which no compiler
checks), a `SAFETY:` comment at every `unsafe`, and a textual lint against the explicit ways to panic, since a
panic ends the interpreter. It does not prove panic-freedom: `--rules` lists what it does not catch.

    tools/lint_rt.py crates examples          every crate in those folders
    tools/lint_rt.py crates/pyttle          one crate
    tools/lint_rt.py --profile binding x.rt   one file, taken as a crate of that profile
    tools/lint_rt.py --rules                  the rules

A finding is printed as `path:line: [rule] message`; the exit status is 1 if there is any.

A crate has one of two profiles: `binding` (kind "pyext", or a name that starts with `py`) may contain `unsafe`
and `extern`; `base`, every other crate, may not. Code under `#[cfg(test)]` or `#[test]`, files declared by
`#[cfg(test)] mod x;`, `tests.rt` and `*_tests.rt` files and `*_tests` crates are test code: only the rules about the
language subset apply there. Rule `test-mod` makes sure such a file is really compiled only for tests.

A crate may have one `.rs` file, `src/flavor.rs`, for what differs between the flavors abi3 and abi3t (tools/flavors.py).
Files in `src/flavor/` inherit no dialect from it, so each has to name it.

Waivers are comments with a reason. `// lint: proven <reason>` waives a panic or float-order finding: at the end
of a line for that line, on a line of its own for the statement, block or function below.
`// lint: bounded-recursion(<reason>)` above a function leaves its calls out of the cycle search.

A file whose first lines carry `GENERATED` (or that is named `vectors_*.rt`) is data: the size limits skip it.
The checks are textual. They resolve calls by name and types by annotation, so they miss what only a type
checker can see. `recursion` follows a call on a `dyn Trait` or `impl Trait` of a crate trait to every
implementation of it, but not a call on a value of a generic type `T: Trait` (bounded by the depth of the type)
nor through closures or function pointers. The call resolution lives in tools/lint_rt_calls.py.
"""

import argparse
import bisect
import re
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # also when loaded by file path (tools/pyext.py)
from lint_rt_calls import recursion_rule, split_top  # noqa: E402

RESERVED_NAMES = {"core", "std", "alloc", "os", "access", "heap", "global"}
MAX_CRATE, MAX_FILE, MAX_FN = 4000, 800, 200
WAIVABLE = {"panic", "float-order"}

# rule -> (profiles or None for all, applies to test code, what it is about)
RULES = {
    "dialect": (None, True, "the crate root starts with `#![dialect(Rust)]`; sources are `.rt` files"),
    "reserved-name": (None, True, "no crate or module is named like a library crate (core, std, alloc, os, ..)"),
    "mod-file": (None, True, "a module `x` is `x.rt`, never `x/mod.rt`"),
    "crate-size": (None, True, f"a crate has at most {MAX_CRATE} lines, unit tests included (or its rattle.toml `max_lines`)"),
    "file-size": (None, True, f"a file has at most {MAX_FILE} lines"),
    "fn-size": (None, True, f"a function has at most {MAX_FN} lines"),
    "std-glob": (None, True, "no glob import of a standard-library module"),
    "forbidden": (None, True, "no union, `static mut`, extern static, variadic, `extern crate`, proc macro, include_bytes!, .."),
    "reserved-word": (None, True, "`ghost`, `requires` and `ensures` are keywords of Rattle"),
    "final-method": (None, True, "no override of a `final` std method (Iterator adapters, `clone_from`, `write_fmt`, `ne`, `lt`, `max`, ..)"),
    "allocator": (None, True, "`#[global_allocator]` only in a `bin` or `pyext` crate"),
    "unsafe": (None, True, "`unsafe` and `extern` only in binding crates (kind pyext, or named py*)"),
    "safety-comment": (("binding",), True, "an `unsafe` block or impl has a `SAFETY:` comment beside it or in its function's comments"),
    "waiver": (None, True, "a waiver has a reason and covers a statement, block or function"),
    "panic": (None, False, "no unwrap, expect (also as paths, `.map(Option::unwrap)`), panic!, unreachable!, todo!, unimplemented!, assert!, process::abort"),
    "test-mod": (None, True, "a `tests.rt` or `*_tests.rt` file is declared by a `mod` under `#[cfg(test)]`"),
    "float-order": (None, False, "no `partial_cmp(..).unwrap()`; compare floats with `total_cmp`"),
    "recursion": (None, False, "no direct or mutual recursion (calls on `dyn`/`impl` of a crate trait reach every impl; generic `T: Trait` receivers are not followed)"),
}
# What can still panic or abort without a finding (printed by --rules).
NOT_CHECKED = [
    "indexing and slicing (`v[i]`, `&s[a..b]`)",
    "integer `/` and `%` (division by zero), and `+ - *` overflow",
    "panicking std methods: `split_at`, `Vec::remove`/`insert`/`swap_remove`, `copy_from_slice`, `chunks(0)`, ..",
    "`RefCell::borrow_mut` while borrowed, and other run-time borrow failures",
    "allocation failure (an abort on both builds), stack overflow from deep data, `process::exit`",
    "calls the textual resolution cannot see: generic `T: Trait` receivers, closures and function pointers",
    "a method of a crate type named `unwrap`/`expect` with another arity is taken as not Option's or Result's",
]


def profile_of(crate, kind):
    return "binding" if kind == "pyext" or crate.startswith("py") else "base"


STRING_START = re.compile(r'(?:[bc]?r(#*)|[bc])?"')


def mask(text):
    """Returns `text` with comments and the contents of string and char literals replaced by spaces (so
    that offsets and lines stay), and the comments as (offset, text) pairs."""
    out, comments, i, n = list(text), [], 0, len(text)

    def blank(start, end):
        for k in range(start, min(end, n)):
            if out[k] != "\n":
                out[k] = " "

    while i < n:
        c = text[i]
        if c == "/" and text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
        elif c == "/" and text.startswith("/*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                step = text[j : j + 2]
                depth += 1 if step == "/*" else -1 if step == "*/" else 0
                j += 2 if step in ("/*", "*/") else 1
        elif c in 'bcr"' and (opened := STRING_START.match(text, i)) and (c == '"' or i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")):
            if opened.group(1) is not None:  # raw string: ends at the quote with the same number of #
                close = '"' + opened.group(1)
                j = text.find(close, opened.end())
                j = n if j < 0 else j
            else:
                close, j = '"', opened.end()
                while j < n and text[j] != '"':
                    j += 2 if text[j] == "\\" else 1
            blank(opened.end(), j)
            i = j + len(close)
            continue
        elif c == "'":
            if text.startswith("\\", i + 1):
                j = text.find("'", i + 3)
                blank(i + 1, j if j > 0 else n)
                i = (j if j > 0 else n) + 1
            elif text.startswith("'", i + 2):
                blank(i + 1, i + 2)
                i += 3
            else:
                i += 1  # a lifetime
            continue
        else:
            i += 1
            continue
        comments.append((i, text[i:j]))
        blank(i, j)
        i = j
    return "".join(out), comments


class Fn:
    def __init__(self, name, owner, start, body, end, line, test, source, in_trait=False, trait=None):
        self.name, self.owner, self.start, self.body, self.end, self.line = name, owner, start, body, end, line
        self.test, self.source, self.in_trait = test, source, in_trait  # in_trait: a trait's default or `impl Trait for`
        self.trait = trait  # the trait of `impl Trait for Type`

    def label(self):
        return f"{self.owner}::{self.name}" if self.owner else self.name


class Source:
    """One file: its text, masked code, comments, bracket pairs, test regions and functions."""

    ATTR_TEST = re.compile(r"#\[(?:test|cfg\(([^\]]*)\))\]")
    OWNER = re.compile(r"\b(impl|trait)\b([^{;]*)\{")
    FN = re.compile(r"\bfn\s+([A-Za-z_]\w*)")

    def __init__(self, path, text, whole_test=False):
        self.path, self.text = path, text
        self.code, self.comments = mask(text)
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.lines = text.split("\n")
        self.pairs = {}
        stack = []
        for m in re.finditer(r"[()\[\]{}]", self.code):
            if m.group() in "([{":
                stack.append(m.start())
            elif stack:
                opened = stack.pop()
                self.pairs[opened], self.pairs[m.start()] = m.start(), opened
        self.test_spans = [(0, len(text))] if whole_test else []
        self.test_mods = []
        for m in self.ATTR_TEST.finditer(self.code):
            if m.group(1) is not None and (not re.search(r"\btest\b", m.group(1)) or "not(" in m.group(1)):
                continue
            end = self.item_end(m.end())
            self.test_spans.append((m.start(), end))
            declared = re.compile(r"\s*(?:#\[[^\]]*\]\s*)*(?:pub(?:\([^)]*\))?\s+)?mod\s+(\w+)\s*;").match(self.code, m.end())
            if declared:
                self.test_mods.append(declared.group(1))
        owners = []
        for m in self.OWNER.finditer(self.code):
            before = self.code[: m.start()].rstrip()
            if m.group(1) == "impl" and before and before[-1] not in "};{]" and not before.endswith(("unsafe", "default")):
                continue  # `impl Trait` in a signature
            implemented = re.split(r"\bfor\b", m.group(2))[0] if m.group(1) == "impl" and re.search(r"\bfor\b", m.group(2)) else None
            in_trait = m.group(1) == "trait" or implemented is not None
            trait = owner_name("impl", implemented) if implemented else None
            owners.append((m.start(), self.pairs.get(m.end() - 1, len(text)), owner_name(m.group(1), m.group(2)), in_trait, trait))
        self.fns = []
        for m in self.FN.finditer(self.code):
            body = self.next_top(m.end(), "{;")
            if body < 0 or self.code[body] == ";":
                continue
            owner = [entry[2:] for entry in owners if entry[0] < m.start() < entry[1]]
            name, in_trait, trait = owner[-1] if owner else (None, False, None)
            self.fns.append(Fn(m.group(1), name, m.start(), body, self.pairs.get(body, len(text)),
                               self.line(m.start()), self.is_test(m.start()), self, in_trait, trait))

    def line(self, offset):
        return bisect.bisect_right(self.starts, offset)

    def is_test(self, offset):
        return any(start <= offset < end for start, end in self.test_spans)

    def next_top(self, index, wanted):
        """The first of the `wanted` characters at or after `index` that is outside (), [] and {}."""
        while index < len(self.code):
            c = self.code[index]
            if c in wanted:
                return index
            index = self.pairs.get(index, index) + 1 if c in "([{" else index + 1
        return -1

    def item_end(self, index):
        """Where the statement or item that starts at `index` ends: after its `;` or its block."""
        end = self.next_top(index, "{;)]}")
        if end >= 0 and self.code[end] in ")]}":
            return end  # a tail expression ends with the block around it
        return len(self.code) if end < 0 else self.pairs.get(end, end) + 1

    def before(self, index):
        """Where the postfix expression that ends just before `index` starts (`a.b(c)[d]?`, `x::y`)."""
        j = index
        while j > 0:
            c = self.code[j - 1]
            if c.isalnum() or c in "_?." or self.code[j - 2 : j] == "::":
                j -= 2 if c == ":" else 1
            elif c in ")]" and (j - 1) in self.pairs:
                j = self.pairs[j - 1]
            elif c.isspace() and self.code[j : j + 1] == "." and self.code[j : j + 2] != "..":
                j -= 1  # a method chain that continues on the next line
            else:
                break
        return j

    def after(self, index):
        """Where the unary/postfix expression that starts at `index` ends, casts included."""
        j, n = index, len(self.code)
        while j < n and self.code[j] in " \n-*&!":
            j += 1
        first = j  # `a * (b + c)`: a bracket right after the operator opens the operand
        while j < n:
            c = self.code[j]
            if c.isalnum() or c == "_" or c == "?" or self.code[j : j + 2] == "::" or (c == "." and self.code[j : j + 2] != ".."):
                j += 2 if c == ":" else 1
            elif c in "([" and j in self.pairs and (j == first or j > index and not self.code[j - 1].isspace()):
                j = self.pairs[j] + 1
            elif (cast := re.compile(r"\s+as\s+[\w:]+").match(self.code, j)):
                j = cast.end()
            else:
                break
        return j


def owner_name(keyword, header):
    """`Type` of `impl<..> Trait for Type<..>` or `impl Type`; the name of a trait."""
    header = header.strip()
    if keyword == "impl" and header.startswith("<"):
        depth = 0
        for index, c in enumerate(header):
            depth += (c == "<") - (c == ">" and header[index - 1 : index] != "-")
            if depth == 0:
                header = header[index + 1 :]
                break
    header = re.split(r"\bwhere\b", re.split(r"\bfor\b", header)[-1])[0].strip()
    found = re.match(r"[&\s]*(?:mut\s+|dyn\s+)?((?:\w+\s*::\s*)*)(\w+)", header)
    return found.group(2) if found else None


RATTLE_ONLY = re.compile(r"^[ \t]*// @rattle-begin[ \t]*$[\s\S]*?^[ \t]*// @rattle-end[ \t]*$|^.*//[ \t]*@rattle[ \t]*$", re.M)


def without_contracts(text):
    """`text` with the lines that only the Rattle build reads left empty, for a crate with `proved = true`: they hold its
    contracts, which are no Rust and are checked by tools/prove.py. A line about `unsafe` code or the allocator stays."""
    stays = re.compile(r"\bunsafe\b|\bextern\b|\bglobal_allocator\b")
    return RATTLE_ONLY.sub(lambda m: "\n".join(line if stays.search(line) else "" for line in m.group().split("\n")), text)


class Crate:
    def __init__(self, name, files, profile, kind, root=None, max_lines=None, proved=False):
        self.name, self.profile, self.kind, self.root = name, profile, kind, root
        self.max_lines = MAX_CRATE if max_lines is None else max_lines  # rattle.toml `max_lines`
        self.max_lines_set = max_lines is not None
        self.whole_test = name.endswith("_tests")
        read = without_contracts if proved else str
        self.sources = [Source(path, read(path.read_text(encoding="utf-8", errors="replace")), self.whole_test) for path in files]
        test_mods = {name for source in self.sources for name in source.test_mods}
        for source in self.sources:
            parts = set(source.path.relative_to(root).with_suffix("").parts) if root else {source.path.stem}
            if parts & test_mods or source.path.stem == "tests" or source.path.stem.endswith("_tests"):
                source.test_spans = [(0, len(source.text))]
                for fn in source.fns:
                    fn.test = True
        self.findings = []

    def report(self, source, line, rule, message):
        profiles, in_tests, _ = RULES[rule]
        if profiles is None or self.profile in profiles:
            self.findings.append((str(source.path if isinstance(source, Source) else source), line, rule, message))


WAIVER = re.compile(r"//+\s*lint:\s*(proven|bounded-recursion)\b\s*\(?([^)\n]*)\)?")


def waivers(crate, source):
    """Lines covered by `// lint: proven`, and the functions under `// lint: bounded-recursion(..)`."""
    covered, bounded = set(), set()
    for offset, text in source.comments:
        text = text[:2] + text[2:].split("//")[0]  # a reason ends where another comment starts
        found = WAIVER.search(text)
        if not found:
            if re.search(r"\blint\s*:", text) and text.startswith("//") and not text.startswith(("///", "//!")):
                crate.report(source, source.line(offset), "waiver", "unknown waiver; use `// lint: proven <reason>` or `// lint: bounded-recursion(<reason>)`")
            continue
        line = source.line(offset)
        if len(found.group(2).strip()) < 3:
            crate.report(source, line, "waiver", "a waiver states its reason")
            continue
        line_start = source.starts[line - 1]
        if source.code[line_start:offset].strip():
            first, last = line, line  # trailing comment: this line
        else:
            start = re.compile(r"(?:\s|#!?\[[^\]]*\])*").match(source.code, source.starts[line] if line < len(source.starts) else len(source.code)).end()
            first, last = source.line(start), source.line(max(start, source.item_end(start) - 1))
            if re.compile(r"(?:pub(?:\([^)]*\))?\s+)?(?:unsafe\s+)?(impl|mod|trait)\b").match(source.code, start):
                crate.report(source, line, "waiver", "a waiver covers a statement, a block or one function, not a whole impl or module")
                continue
        if found.group(1) == "proven":
            covered.update(range(first, last + 1))
        else:
            bounded.update(fn for fn in source.fns if first <= fn.line <= last)
    return covered, bounded


PANIC = re.compile(r"(?:\.|\b(?:Option|Result)\s*(?:::\s*<[^;{}]*?>\s*)?::)\s*(unwrap|expect|unwrap_err|expect_err|unwrap_unchecked)\s*\(|\b(panic|unreachable|todo|unimplemented|assert|assert_eq|assert_ne|debug_assert|debug_assert_eq|debug_assert_ne)\s*!")
# `.map(Option::unwrap)`: the path form, not called on the spot
PANIC_PATH = re.compile(r"\b(?:Option|Result)\s*(?:::\s*<[^;{}]*?>\s*)?::\s*(unwrap|expect|unwrap_err|expect_err|unwrap_unchecked)\b(?!\s*\()|\bprocess\s*::\s*(abort)\b")
FLOAT_ORDER = re.compile(r"\bpartial_cmp\s*\(")
TEXT_RULES = [  # (rule, pattern, message)
    ("std-glob", re.compile(r"\buse\s+(?:::)?(?:std|core|alloc)::[^;]*\*"), "glob import of a standard-library module: name what is used"),
    ("forbidden", re.compile(r"\bunion\s+\w+\s*(?:<[^>{]*>)?\s*\{"), "unions are outside the dual-compile subset"),
    # an item, not the type `&'static mut T` (the lifetime keeps its quote in the masked code)
    ("forbidden", re.compile(r"(?<!')\bstatic\s+mut\b"), "`static mut` is outside the dual-compile subset; use an atomic"),
    ("forbidden", re.compile(r"\bextern\s+crate\b"), "`extern crate`: dependencies come from rattle.toml"),
    ("forbidden", re.compile(r"\.\.\.\s*\)"), "variadic functions are outside the dual-compile subset"),
    ("forbidden", re.compile(r"#\[proc_macro|\b(?:paste|concat_idents)\s*!"), "proc macros and identifier pasting are outside the dual-compile subset"),
    ("reserved-word", re.compile(r"\b(?:ghost|requires|ensures)\b"), "this identifier is a keyword of Rattle"),
    ("forbidden", re.compile(r"\bsize_of_val\s*(?:::\s*<[^;{}]*?>\s*)?\("), "`size_of_val` refuses a slice, str or dyn under Rattle: use `len * size_of::<T>()`"),
    ("forbidden", re.compile(r"\bBox\s*::\s*leak\s*\([^;]*\binto_boxed_(?:str|slice)\b"), "Rattle's `into_boxed_str`/`_slice` is no `Box`: use `String::leak` or `Vec::leak`"),
    ("forbidden", re.compile(r"\binclude_bytes\s*!|#\[repr\([^)]*\bpacked\b|\bAsRef\s*<\s*(?:(?:\w+::)*(?:str|Path)\b|\[)"),
     "outside the dual-compile subset (include_bytes!, repr(packed), AsRef<str|Path|[T]> bounds)"),
    ("forbidden", CFG_FEATURE := re.compile(r"#\[cfg\([^\]]*\bfeature\b"), "`cfg(feature = ..)` does not work in `.rt` files: put the item into `src/flavor.rs`"),
]
FINAL_IMPL = re.compile(r"\bimpl\b[^{;]*?\b(Iterator|DoubleEndedIterator|Clone|Write|Read|PartialEq|PartialOrd|Ord)\s*(?:<[^{;]*>)?\s+for\b[^{;]*\{")
FINAL = {"Clone": {"clone_from"}, "Write": {"write_fmt", "by_ref"}, "Read": {"by_ref", "bytes", "chain", "take"}, "PartialEq": {"ne"},
         "PartialOrd": {"lt", "le", "gt", "ge"}, "Ord": {"min", "max", "clamp"}}  # Iterator: only these may be defined
ITERATOR_OWN = {"next", "size_hint", "nth", "count", "last", "next_back", "nth_back"}


def line_rules(crate, source, covered):
    code = source.code

    def emit(offset, rule, message):
        line = source.line(offset)
        if RULES[rule][1] or not source.is_test(offset):
            if not (rule in WAIVABLE and line in covered):
                crate.report(source, line, rule, message)

    for rule, pattern, message in TEXT_RULES:
        if pattern is CFG_FEATURE and source.path.suffix == ".rs":
            continue
        for m in pattern.finditer(code):
            emit(m.start(), rule, message)
    ordered = set()
    for m in FLOAT_ORDER.finditer(code):
        close = source.pairs.get(m.end() - 1, m.end())
        tail = re.compile(r"\s*\.\s*(unwrap|expect)\s*\(").match(code, close + 1)
        if tail:
            ordered.add(tail.start(1))
            emit(m.start(), "float-order", "`partial_cmp(..).unwrap()` panics on NaN: use `total_cmp`")
    for m in PANIC.finditer(code):
        inner = code[m.end() : source.pairs.get(m.end() - 1, m.end())] if m.group(1) else ""
        arity = len(split_top(inner)) if inner.strip() else 0
        if m.group().startswith(".") and arity != (1 if m.group(1).startswith("expect") else 0):
            continue  # not Option's or Result's: a crate method of the same name (`args.expect(2, "..")`)
        if m.start(1) not in ordered:
            what = f"`{m.group(1)}()`" if m.group(1) else f"`{m.group(2)}!`"
            emit(m.start(), "panic", f"{what} aborts the process: return an error instead")
    for m in PANIC_PATH.finditer(code):
        what = "`process::abort`" if m.group(2) else f"`{m.group(1)}` as a function"
        emit(m.start(), "panic", f"{what} aborts the process: return an error instead")
    extern_blocks = [(m.end(), source.pairs.get(m.end() - 1, m.end())) for m in re.finditer(r'\bextern\s*(?:"[^"]*")?\s*\{', code)]
    for m in re.finditer(r"\bstatic\b", code):
        if any(start < m.start() < end for start, end in extern_blocks):
            emit(m.start(), "forbidden", "extern statics are outside the dual-compile subset: read the value through a C function")
    if crate.profile != "binding":
        for m in re.finditer(r"\b(unsafe|extern)\b", code):
            emit(m.start(), "unsafe", f"`{m.group(1)}` is allowed only in binding crates (kind pyext, or named py*)")
    if crate.kind not in ("bin", "pyext"):
        for m in re.finditer(r"#\[global_allocator\]", code):
            emit(m.start(), "allocator", "`#[global_allocator]` belongs in the root crate of a program or extension")
    for m in FINAL_IMPL.finditer(code):  # `final` std methods cannot be overridden in Rattle
        trait, end = m.group(1), source.pairs.get(m.end() - 1, m.end())
        for fn in source.fns:
            if m.end() <= fn.start < end and (fn.name not in ITERATOR_OWN if "Iterator" in trait else fn.name in FINAL[trait]):
                emit(fn.start, "final-method", f"`{trait}::{fn.name}` is `final` in Rattle's std: write a named function")


def safety_comments(crate, source):
    """Binding crates: every `unsafe` needs a justification within reach."""
    if crate.profile != "binding":
        return
    comment_lines = {}
    for offset, text in source.comments:
        for extra in range(text.count("\n") + 1):
            comment_lines.setdefault(source.line(offset) + extra, "")
            comment_lines[source.line(offset) + extra] += text
    is_safety = lambda text: re.search(r"\bsafety\s*:", text, re.I) is not None
    for m in re.finditer(r"\bunsafe\s*(?:\{|impl\b)", source.code):
        line = source.line(m.start())
        if any(is_safety(comment_lines.get(candidate, "")) for candidate in range(line - 3, line + 1)):
            continue
        inside = [fn for fn in source.fns if fn.start <= m.start() <= fn.end]
        first = min((fn.line for fn in inside), default=line)
        while first > 1 and (first - 1 in comment_lines or source.lines[first - 2].lstrip().startswith("#[")):
            first -= 1
        if not any(is_safety(comment_lines.get(candidate, "")) for candidate in range(first, line)):
            crate.report(source, line, "safety-comment", "`unsafe` without a `SAFETY:` comment beside it or in its function's comments")


def declarations(crate):
    """Crate-wide tables for the call resolution: struct fields, enum payloads and return types."""
    crate.fields, crate.variants, crate.returns = {}, {}, {}
    for source in crate.sources:
        code = source.code
        for m in re.finditer(r"\b(struct|enum)\s+(\w+)\s*(?:<[^>{(;]*>)?\s*(?:where[^{;]*)?([{(])", code):
            body = code[m.end() : source.pairs.get(m.end() - 1, m.end())]
            for position, field in enumerate(split_top(body)):
                if m.group(1) == "enum":
                    variant = re.fullmatch(r"\s*(?:#\[[^\]]*\]\s*)*(\w+)\s*\(([^()]*)\)\s*", field)
                    if variant and len(split_top(variant.group(2))) == 1:
                        crate.variants[(m.group(2), variant.group(1))] = variant.group(2).strip()
                    continue
                named = re.match(r"\s*(?:#\[[^\]]*\]\s*)*(?:pub(?:\([^)]*\))?\s+)?(\w+)\s*:\s*(.+)", field, re.S)
                name, kind = (named.group(1), named.group(2)) if named and m.group(3) == "{" else (str(position), field)
                crate.fields[(m.group(2), name)] = kind.strip()
        for fn in source.fns:
            returned = re.search(r"->\s*(.+?)\s*(?:where\b.*)?$", code[fn.start : fn.body].strip(), re.S)
            crate.returns[(fn.owner, fn.name)] = returned.group(1) if returned else "()"


def structure_rules(crate):
    """Names, the root's first line and the size limits."""
    if crate.name in RESERVED_NAMES:
        crate.report(crate.root or crate.name, 1, "reserved-name", f"a crate cannot be named `{crate.name}`: that is a library crate of Rattle")
    total = 0
    for source in crate.sources:
        path, count = source.path, len(source.lines) - (1 if source.text.endswith("\n") else 0)
        generated = path.name.startswith("vectors_") or any(re.search(r"\bGENERATED\b|@generated", line) for line in source.lines[:5])
        flavor = crate.root is not None and path == crate.root / "flavor.rs"
        if path.suffix != ".rt" and not flavor:
            crate.report(source, 1, "dialect", "sources are `.rt` files, except `src/flavor.rs`, where `cfg(feature = ..)` works")
        if crate.root and path.is_relative_to(crate.root / "flavor") and source.lines[0].strip() != "#![dialect(Rust)]":
            crate.report(source, 1, "dialect", "a file below `flavor.rs` starts with `#![dialect(Rust)]`: it inherits none from a `.rs` file")
        if path.name == "mod.rt":
            crate.report(source, 1, "mod-file", "write module `x` as `x.rt`, not `x/mod.rt`")
        relative = path.relative_to(crate.root).parts if crate.root else (path.name,)
        for part in relative:
            if part.removesuffix(".rt") in RESERVED_NAMES:
                crate.report(source, 1, "reserved-name", f"a module cannot be named `{part.removesuffix('.rt')}`: the name resolves to a library crate under Rattle")
        for m in re.finditer(r"\bmod\s+(\w+)\s*[{;]", source.code):
            if m.group(1) in RESERVED_NAMES:
                crate.report(source, source.line(m.start()), "reserved-name", f"a module cannot be named `{m.group(1)}`: the name resolves to a library crate under Rattle")
        if crate.root and path.name in ("lib.rt", "main.rt") and path.parent == crate.root and source.lines[0].strip() != "#![dialect(Rust)]":
            crate.report(source, 1, "dialect", "the first line of a crate root is `#![dialect(Rust)]`")
        if generated:
            continue
        total += count
        if count > MAX_FILE:
            crate.report(source, 1, "file-size", f"{count} lines; the limit is {MAX_FILE}")
        for fn in source.fns:
            length = source.line(fn.end) - fn.line + 1
            if length > MAX_FN:
                crate.report(source, fn.line, "fn-size", f"`{fn.label()}` has {length} lines; the limit is {MAX_FN}")
    limit = crate.max_lines
    if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
        crate.report(crate.root or crate.name, 1, "crate-size", f"`max_lines = {limit!r}` in rattle.toml is not a positive integer")
    elif total > limit:
        where = "rattle.toml `max_lines`" if crate.max_lines_set else "the default"
        crate.report(crate.root or crate.name, 1, "crate-size", f"{total} lines; the limit is {limit} ({where}): split the crate, or raise `max_lines` in rattle.toml with a reason")


def test_mod_rule(crate):
    """A `tests.rt` or `*_tests.rt` file counts as test code by its name alone, so its declaration must say so too."""
    names = {source.path.stem for source in crate.sources if source.path.stem == "tests" or source.path.stem.endswith("_tests")}
    if crate.whole_test or not names:
        return
    for source in crate.sources:
        for m in re.finditer(rf"\bmod\s+({'|'.join(sorted(names))})\s*;", source.code):
            if not source.is_test(m.start()):
                crate.report(source, source.line(m.start()), "test-mod", f"`mod {m.group(1)};` is not under `#[cfg(test)]`, so its code is built into the library unlinted")


def lint(crate):
    declarations(crate)
    structure_rules(crate)
    test_mod_rule(crate)
    bounded = set()
    for source in crate.sources:
        covered, waived = waivers(crate, source)
        bounded |= waived
        line_rules(crate, source, covered)
        safety_comments(crate, source)
    recursion_rule(crate, bounded)
    return sorted(set(crate.findings))


def manifest(path):
    """The nearest rattle.toml above `path`, parsed (empty if there is none), and its folder."""
    for folder in [path, *path.parents]:
        if (folder / "rattle.toml").is_file():
            with open(folder / "rattle.toml", "rb") as handle:
                return tomllib.load(handle), folder
    return {}, path


def crates_at(path, profile=None, kind=None):
    """The crates at `path`."""
    path = path.resolve()
    if path.is_file():
        return [Crate(path.stem, [path], profile or "base", kind or "lib")]
    folders = [path] if (path / "src").is_dir() else sorted(child for child in path.iterdir() if (child / "src").is_dir())
    toml, top = manifest(path)
    specs = toml.get("crates", {})
    # a crate is named by its manifest entry, whatever its folder is called; entries inside `path` are linted too
    named = {(top / spec["path"]).resolve(): name for name, spec in specs.items() if isinstance(spec.get("path"), str)}
    folders += sorted(folder for folder in named if folder not in folders and folder.is_relative_to(path) and (folder / "src").is_dir())
    found = []
    for folder in folders:
        files = sorted(file for file in (folder / "src").rglob("*") if file.suffix in (".rt", ".rs"))
        name = named.get(folder, folder.name)
        spec = specs.get(name, {})
        its_kind = kind or spec.get("kind", "lib")
        found.append(Crate(name, files, profile or profile_of(name, its_kind), its_kind, folder / "src", spec.get("max_lines"),
                           spec.get("proved") is True))
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description="lint of the Rust-dialect Rattle crates")
    parser.add_argument("paths", nargs="*", type=Path, help="a crate, a folder of crates, or one .rt file")
    parser.add_argument("--profile", choices=["binding", "base"], help="override the profile")
    parser.add_argument("--kind", choices=["lib", "bin", "pyext"], help="override the crate kind of rattle.toml")
    parser.add_argument("--rules", action="store_true", help="list the rules and exit")
    parser.add_argument("--quiet", action="store_true", help="print only the findings")
    args = parser.parse_args(argv)
    if args.rules:
        for rule, (profiles, in_tests, about) in RULES.items():
            print(f"{rule:15} {'/'.join(profiles) if profiles else 'all':12} {'' if in_tests else 'not in tests':13} {about}")
        print("\nNot checked (the checks are textual):")
        for item in NOT_CHECKED:
            print(f"  - {item}")
        return 0
    if not args.paths:
        parser.error("name a crate, a folder of crates or a file")
    count, crates = 0, 0
    for path in args.paths:
        if not path.exists():
            parser.error(f"{path} does not exist")
        for crate in crates_at(path, args.profile, args.kind):
            crates += 1
            for file, line, rule, message in lint(crate):
                count += 1
                print(f"{shown(file)}:{line}: [{rule}] {message}")
    if not args.quiet:
        print(f"lint_rt: {crates} crate{'s' * (crates != 1)}, {count} finding{'s' * (count != 1)}", file=sys.stderr)
    return 1 if count else 0


def shown(file):
    path = Path(file)
    return path.relative_to(Path.cwd()) if path.is_relative_to(Path.cwd()) else path


if __name__ == "__main__":
    sys.exit(main())
