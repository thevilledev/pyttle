"""Call resolution of tools/lint_rt.py: what the names inside a function are, and the `recursion` rule.

The resolution is textual (annotations, patterns, crate-wide tables of fields and return types built by
`lint_rt.declarations`); see lint_rt's module notes for what it cannot see.
"""

import re


def split_top(text, separator=","):
    """Splits at separators that are outside every bracket."""
    parts, depth, start = [], 0, 0
    for index, c in enumerate(text):
        if c in "([{<":
            depth += 1
        elif c in ")]}>" and not (c == ">" and text[index - 1 : index] == "-"):
            depth -= 1
        elif c == separator and depth <= 0:
            parts.append(text[start:index])
            start = index + 1
    return parts + [text[start:]]


STD_METHODS = set("""len is_empty push pop get get_mut insert remove contains contains_key clear extend iter iter_mut
into_iter next map filter fold sum min max abs sqrt clone eq ne cmp partial_cmp total_cmp hash fmt to_string as_str
as_slice as_bytes as_ref as_mut first last push_str reserve truncate resize sort sort_by dedup retain drain split join
trim parse write read flush keys values entry take replace swap to_vec to_owned into from default new capacity floor
ceil round is_finite is_nan is_infinite signum to_bits from_bits powi powf exp ln sin cos tan atan2 trunc fract is_some
is_none is_ok is_err ok_or ok_or_else and_then unwrap_or unwrap_or_else map_err as_ptr starts_with ends_with chars
bytes lines find position any all count rev enumerate zip skip chain windows chunks copied cloned collect
extend_from_slice copy_from_slice try_reserve try_reserve_exact with_capacity""".split())
STD_PREFIXES = ("checked_", "wrapping_", "saturating_", "overflowing_", "to_", "from_", "is_ascii")
CALL = re.compile(r"\b([A-Za-z_]\w*)\s*(?:::\s*<[^;{}()]*>\s*)?\(")
KEYWORDS = {"if", "while", "match", "return", "for", "in", "loop", "fn", "let", "as", "move", "else", "where", "impl", "pub", "crate", "super", "self", "Self", "unsafe"}
CONTAINER = re.compile(r"(?:Option|Vec|VecDeque|Box|Rc|Arc|Result|BTreeSet|HashSet|Cell)\s*<(.*)>")


def strip_ref(kind):
    return re.sub(r"^(?:&\s*(?:'\w+\s+)?(?:mut\s+)?)+", "", (kind or "").strip()) or None


def element(kind):
    """`T` of `Vec<T>`, `Option<&T>`, `[T]`, `&[T; N]` (what iterating or mapping over it yields)."""
    kind = strip_ref(kind) or ""
    found = CONTAINER.fullmatch(kind) or re.fullmatch(r"\[(.*?)(?:;.*)?\]", kind)
    return strip_ref(split_top(found.group(1))[0]) if found else None


class Locals:
    """What the names inside one function are, as far as annotations and patterns tell: parameters, typed
    `let`s, `Enum::Variant(x)` patterns, and loop or closure variables over a collection of known type. A name
    can be bound several times (one per match arm); a use sees the last binding before it."""

    def __init__(self, crate, fn):
        self.crate, self.fn, self.bound, code = crate, fn, {}, fn.source.code
        if not hasattr(crate, "types"):  # the crate's own types: those with methods or fields
            crate.types = {f.owner for source in crate.sources for f in source.fns} | {name for name, _ in crate.fields}
        head, body = code[fn.start : fn.body], code[fn.body : fn.end]
        if fn.owner:
            self.bind("self", fn.start, fn.owner)
        for m in re.finditer(r"[(,]\s*(?:mut\s+)?(\w+)\s*:\s*([^,()]+)", head):
            self.bind(m.group(1), fn.start, m.group(2))
        for m in re.finditer(r"\blet\s+(?:mut\s+)?(\w+)\s*:\s*([^=;]+)", body):
            self.bind(m.group(1), fn.body + m.start(), m.group(2))
        for m in re.finditer(r"\b(\w+)\s*::\s*(\w+)\s*\(\s*(?:ref\s+)?(?:mut\s+)?(\w+)\s*\)", body):
            payload = crate.variants.get((fn.owner if m.group(1) == "Self" else m.group(1), m.group(2)))
            if payload:
                self.bind(m.group(3), fn.body + m.start(), payload)
        loops = r"\bfor\s+&?(?:mut\s+)?(\w+)\s+in\s+([^{]+)\{|\blet\s+Some\s*\(\s*&?(\w+)\s*\)\s*=\s*([^{;=]+?)\.(?:pop|last|first|get|next)\("
        for m in re.finditer(loops, body):
            self.bind(m.group(1) or m.group(3), fn.body + m.start(), element(self.of(m.group(2) or m.group(4), fn.body + m.start())))
        for m in re.finditer(r"[(,]\s*(?:move\s*)?\|\s*&?(?:mut\s+)?(\w+)\s*(?::[^|]*)?\|", body):
            opened = fn.body + m.start()
            while code[opened] != "(" and opened > fn.body:  # back to the argument list the closure is in
                opened = fn.source.pairs.get(opened, opened) - 1 if code[opened] in ")]}" else opened - 1
            dot = code.rfind(".", 0, opened)
            if dot > 0 and re.fullmatch(r"\s*\w+\s*", code[dot + 1 : opened]):
                self.bind(m.group(1), fn.body + m.start(), element(self.of(code[fn.source.before(dot) : dot], dot)))

    def bind(self, name, at, kind):
        self.bound.setdefault(name, []).append((at, kind))
        self.bound[name].sort(key=lambda pair: pair[0])

    def lookup(self, name, at):
        found = [kind for offset, kind in self.bound.get(name, []) if offset <= at]
        return found[-1] if found else None

    def of(self, text, at, receiver=False):
        """The type of an expression used at offset `at`, or None. For a loop or closure source, adapters that
        keep the element type are dropped (`v.iter()`); a method receiver keeps them (`v.as_slice()` is no Vec)."""
        text = re.sub(r"\s+", "", text).lstrip("&*").removeprefix("mut")
        adapters = "clone" if receiver else "iter|iter_mut|into_iter|as_slice|as_ref|clone"
        text = re.sub(rf"(?:\.(?:{adapters})\(\))+$", "", text)
        static = re.match(r"(?:\w+::)*([A-Z]\w*)(?:::<[^<>]*>)?::(\w+)\(", text)
        if static:  # `path::Type::f(..)`: what `f` returns; a type of no crate is std's or another crate's
            close, depth = len(text), 0
            for index in range(static.end() - 1, len(text)):
                depth += (text[index] == "(") - (text[index] == ")")
                if depth == 0:
                    close = index
                    break
            owner = self.fn.owner if static.group(1) == "Self" else static.group(1)
            kind = self.crate.returns.get((owner, static.group(2)))
            kind = owner if kind is None and owner not in self.crate.types else re.sub(r"\bSelf\b", owner, kind or "") or None
            found = re.fullmatch(r"(\??(?:\.\w+(?:\(.*?\))?\??)*)((?:\[[^\]]*\])*)", text[close + 1 :])
        else:
            found = re.fullmatch(r"(\w+)((?:\.\w+(?:\(.*?\))?\??)*)((?:\[[^\]]*\])*)", text)
            kind = self.lookup(found.group(1), at) if found else None
        if not found:
            return None
        steps = found.group(1) if static else found.group(2)
        if steps.startswith("?"):  # `Type::f(..)?`
            kind, steps = unwrap(kind), steps[1:]
        for step in re.findall(r"\.(\w+)(\(.*?\))?(\?)?", steps):
            owner = head_type(kind)
            kind = self.crate.returns.get((owner, step[0])) if step[1] else self.crate.fields.get((owner, step[0]))
            if step[2]:  # `?` takes the value out of a Result or Option
                kind = unwrap(kind)
        return element(kind) if found.group(2 if static else 3) else kind


def unwrap(kind):
    """`T` of `Result<T, E>`, `Option<T>` and of a result alias named `Res` or `PyResult`."""
    inner = re.fullmatch(r"(?:Result|Option|Res|PyResult)\s*<(.*)>", strip_ref(kind) or "")
    return split_top(inner.group(1))[0].strip() if inner else None


def head_type(kind):
    """The type a method call on a value of `kind` resolves on: `Foo` of `&mut Foo<T>`, `Box<Foo>`, `Rc<Foo>`."""
    kind = strip_ref(kind) or ""
    while (inner := re.fullmatch(r"(?:Box|Rc|Arc)\s*<(.*)>", kind)):
        kind = strip_ref(inner.group(1)) or ""
    found = re.match(r"(?:dyn\s+|impl\s+)?(?:\w+\s*::\s*)*(\w+)", kind)
    return found.group(1) if found else None


def recursion_rule(crate, bounded):
    fns = [fn for source in crate.sources for fn in source.fns if not fn.test]
    methods, free, typed = {}, {}, set()
    for index, fn in enumerate(fns):
        (methods if fn.owner else free).setdefault(fn.name, []).append(index)
        typed.add(fn.owner)
    traits = {m.group(1) for source in crate.sources for m in re.finditer(r"\btrait\s+(\w+)", source.code)}
    implemented = {}  # type -> the crate traits it implements
    for fn in fns:
        if fn.trait in traits:
            implemented.setdefault(fn.owner, set()).add(fn.trait)

    def of(owner, name):
        """Methods `name` a call on a value of type `owner` can reach. On a crate trait (`dyn Trait`, `impl Trait`,
        `self` in a default method) that is every implementation; on a type, its own or else a trait default."""
        found = [i for i in methods.get(name, []) if fns[i].owner == owner or owner in traits and fns[i].trait == owner]
        return found or [i for i in methods.get(name, []) if fns[i].owner in implemented.get(owner, ())]

    edges = {}
    for index, fn in enumerate(fns):
        targets, source = set(), fn.source
        edges[index] = targets
        if fn in bounded:
            continue
        local = Locals(crate, fn)
        generics = set(re.findall(r"[<,]\s*(\w+)\s*[:,>]", source.code[fn.start : fn.body].split("(")[0]))
        for m in CALL.finditer(source.code, fn.body, fn.end):
            name, at = m.group(1), m.start()
            if name in KEYWORDS or source.code[m.end() - 2 : m.end()] == "!(":
                continue
            before = source.code[:at].rstrip()
            if before.endswith("."):
                kind = local.of(source.code[source.before(len(before) - 1) : len(before) - 1], at, receiver=True)
                if kind is not None:  # the receiver's type decides; a type of no crate type is std's or another crate's
                    targets.update(of(head_type(kind), name))
                elif name not in STD_METHODS and not name.startswith(STD_PREFIXES):
                    # Unknown receiver: inherent methods by name; trait methods are dispatched by type.
                    targets.update(i for i in methods.get(name, []) if not fns[i].in_trait)
            elif before.endswith("::"):
                qualifier = re.search(r"(\w+)\s*(?:<[^<>]*>)?\s*::$", before)
                owner = qualifier.group(1) if qualifier else ""
                if owner == "Self":
                    targets.update(of(fn.owner, name))
                elif owner in typed:
                    targets.update(of(owner, name))
                elif owner in ("crate", "super", "self"):
                    targets.update(free.get(name, []))
                elif owner[:1].islower():  # a module of this crate; else another crate or a macro's glue module
                    targets.update(i for i in free.get(name, []) if fns[i].source.path.stem == owner)
                # `T::name(..)` on a type parameter: a call to another instance, bounded by the type's depth.
            elif not before.endswith("fn") and name in free and name not in generics:
                same_file = [i for i in free[name] if fns[i].source is source]
                targets.update(same_file or free[name])
    for group in cycles(edges):
        names = " -> ".join(fns[i].label() for i in group)
        for i in group:
            message = f"`{fns[i].label()}` calls itself" if len(group) == 1 else f"`{fns[i].label()}` is in a call cycle ({names})"
            crate.report(fns[i].source, fns[i].line, "recursion", message + ": use a loop with an explicit stack, or `// lint: bounded-recursion(<reason>)`")


def cycles(edges):
    """Strongly connected components with a cycle (Tarjan, iterative), each sorted."""
    index, low, stack, on_stack, found, work = {}, {}, [], set(), [], []

    def visit(node):
        index[node] = low[node] = len(index)
        stack.append(node)
        on_stack.add(node)
        work.append((node, iter(sorted(edges[node]))))

    for root in edges:
        if root not in index:
            visit(root)
        while work:
            node, successors = work[-1]
            for successor in successors:
                if successor not in index:
                    visit(successor)
                    break
                if successor in on_stack:
                    low[node] = min(low[node], index[successor])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[node])
                if low[node] == index[node]:
                    group = stack[stack.index(node):]
                    del stack[stack.index(node):]
                    on_stack.difference_update(group)
                    if len(group) > 1 or node in edges[node]:
                        found.append(sorted(group))
    return found
