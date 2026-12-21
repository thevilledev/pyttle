"""Map and set conversions, the PySet / PySlice / PyIterator wrappers,
*args / **kwargs capture, __text_signature__, Python names of functions named after Rust keywords,
Result<T, E: Into<PyErr>> returns, the re-entrancy depth guard, setter-only property docs and the other operand of
__richcmp__. Demo code: crates/pydemo/src/extras.rt and holders.rt."""

import inspect
import os
import subprocess
import sys
import textwrap
import threading
from collections import OrderedDict

import pytest

import pydemo
from pydemo import Bag, Counter, Holder, Seq


# ---- maps and sets ---------------------------------------------------------------------------------------------


def test_btreemap_round_trip_sorts_keys():
    assert pydemo.id_btreemap({"b": 2, "a": 1, "c": -3}) == {"a": 1, "b": 2, "c": -3}
    assert list(pydemo.id_btreemap({"b": 2, "a": 1})) == ["a", "b"]
    assert pydemo.id_btreemap({}) == {}


def test_hashmap_and_nested_maps():
    assert pydemo.id_hashmap({1: [1.5, 2.0], -7: []}) == {1: [1.5, 2.0], -7: []}
    assert pydemo.id_nested_map({"k": {2: True, 1: False}}) == {"k": {1: False, 2: True}}
    assert pydemo.id_map_list([{"a": None}, {"b": 3}]) == [{"a": None}, {"b": 3}]
    assert pydemo.word_counts("a b a c a") == {"a": 3, "b": 1, "c": 1}


def test_dict_subclasses_are_dicts():
    assert pydemo.id_btreemap(OrderedDict([("z", 1), ("y", 2)])) == {"y": 2, "z": 1}


@pytest.mark.parametrize("value", [[("a", 1)], "ab", None, 3, {"a"}])
def test_maps_accept_only_dicts(value):
    with pytest.raises(TypeError, match="argument 'value': expected dict, got"):
        pydemo.id_btreemap(value)


def test_map_conversion_errors_name_the_problem():
    with pytest.raises(TypeError, match="argument 'value': dict value: 'str' object cannot be interpreted"):
        pydemo.id_btreemap({"a": "not an int"})
    with pytest.raises(TypeError, match="argument 'value': dict key: expected str, got int"):
        pydemo.id_btreemap({1: 1})
    with pytest.raises(OverflowError):
        pydemo.id_btreemap({"a": 2**64})


class Distinct(str):
    """A str that is a different dict key from the plain str of the same text."""

    def __hash__(self):
        return hash(("distinct", str(self)))

    def __eq__(self, other):
        return isinstance(other, Distinct) and str.__eq__(self, other)


def test_equal_keys_after_conversion_keep_the_last_value():
    assert pydemo.id_btreemap({"a": 1, Distinct("a"): 2}) == {"a": 2}
    assert pydemo.id_btreemap({Distinct("a"): 2, "a": 1}) == {"a": 1}
    assert pydemo.id_hashset({"a", Distinct("a")}) == {"a"}


def test_sets_round_trip():
    assert pydemo.id_btreeset({3, 1, 2}) == {1, 2, 3}
    assert pydemo.id_btreeset(frozenset()) == set()
    assert pydemo.id_hashset(frozenset({"x", "y"})) == {"x", "y"}
    assert type(pydemo.id_btreeset({1})) is set


@pytest.mark.parametrize("value", [[1, 2], (1,), {1: 2}, "ab", range(3)])
def test_sets_accept_only_sets(value):
    with pytest.raises(TypeError, match="expected set, got"):
        pydemo.id_btreeset(value)


def test_set_item_conversion_error():
    with pytest.raises(TypeError, match="argument 'value': set item: 'str' object cannot be interpreted"):
        pydemo.id_btreeset({1, "two"})


def test_sorted_keys_of_any_values():
    assert pydemo.sorted_keys({"b": object(), "a": None}) == ["a", "b"]


# ---- PySet, PySlice, PyIterator ------------------------------------------------------------------------------


def test_pyset_construction_and_queries():
    assert pydemo.set_of([1, 2, 2, "a"]) == {1, 2, "a"}
    frozen = pydemo.set_of([1, 2], frozen=True)
    assert type(frozen) is frozenset and frozen == {1, 2}
    assert pydemo.set_facts({1, 2}, 2) == (2, True, False)
    assert pydemo.set_facts(frozenset({1}), 3) == (1, False, True)
    assert sorted(pydemo.set_items({3, 1, 2})) == [1, 2, 3]


def test_pyset_changes_and_errors():
    target = {1}
    assert pydemo.set_add(target, 2) is None and target == {1, 2}
    assert pydemo.set_discard(target, 1) is True and pydemo.set_discard(target, 9) is False
    assert target == {2}
    with pytest.raises(TypeError, match="frozenset cannot be changed"):
        pydemo.set_add(frozenset({1}), 2)
    with pytest.raises(TypeError, match="unhashable"):
        pydemo.set_of([[1]])
    with pytest.raises(TypeError, match="unhashable"):
        pydemo.set_facts({1}, [])
    with pytest.raises(TypeError, match="expected set, got list"):
        pydemo.set_facts([1], 1)


@pytest.mark.parametrize(
    "s, length",
    [(slice(None), 5), (slice(1, 4), 5), (slice(None, None, -1), 5), (slice(-100, 100, 3), 7), (slice(5, 1), 3),
     (slice(2**70, -2**70, -2), 10), (slice(None), 0)],
)
def test_slice_indices_match_python(s, length):
    start, stop, step = s.indices(length)
    assert pydemo.slice_indices(s, length) == (start, stop, step, len(range(start, stop, step)))


def test_slice_errors_and_construction():
    with pytest.raises(ValueError, match="slice step cannot be zero"):
        pydemo.slice_indices(slice(None, None, 0), 3)
    with pytest.raises(TypeError, match="expected slice, got range"):
        pydemo.slice_indices(range(3), 3)
    assert pydemo.make_slice() == slice(None, None, None)
    assert pydemo.make_slice(1, stop=-1, step=2) == slice(1, -1, 2)


def test_iterator_wrapper():
    assert pydemo.iter_sum(x * 0.5 for x in range(5)) == 5.0
    assert pydemo.iter_sum({1.0: None, 2.0: None}) == 3.0
    assert pydemo.iter_take(iter(range(10)), 3) == [0, 1, 2]
    assert pydemo.iter_take([], 3) == []
    source = iter([1, 2])
    assert pydemo.iter_of(source) is source
    with pytest.raises(TypeError, match="not iterable"):
        pydemo.iter_sum(3)


def test_iterator_errors_propagate():
    def broken():
        yield 1.0
        raise KeyError("inside")

    with pytest.raises(KeyError, match="inside"):
        pydemo.iter_sum(broken())
    with pytest.raises(TypeError):
        pydemo.iter_sum(["x"])


def test_iterator_takes_only_what_it_needs():
    seen = []

    def counting():
        for index in range(100):
            seen.append(index)
            yield index

    assert pydemo.iter_take(counting(), 2) == [0, 1]
    assert seen == [0, 1]


def test_slicing_class():
    seq = Seq([1, 2, 3, 4, 5])
    assert (seq[0], seq[-1], len(seq)) == (1, 5, 5)
    assert seq[1:4] == [2, 3, 4] and seq[::-2] == [5, 3, 1] and seq[10:] == []
    assert list(seq) == [1, 2, 3, 4, 5]
    with pytest.raises(IndexError, match="Seq index out of range"):
        seq[5]
    with pytest.raises(TypeError):
        seq["a"]


# ---- *args and **kwargs --------------------------------------------------------------------------------------


def test_varargs_collect_everything():
    assert pydemo.collect(1, 2, 3, b=5, z=9) == (1, (2, 3), 5, {"z": 9})
    assert pydemo.collect(a=1) == (1, (), 2, {})
    assert pydemo.collect(1, a2=2) == (1, (), 2, {"a2": 2})
    assert pydemo.star_count() == 0 and pydemo.star_count(*range(50)) == 50
    assert pydemo.keyword_names(x=1, a=2) == ["a", "x"]


def test_varargs_binding_errors():
    with pytest.raises(TypeError, match=r"collect\(\) missing required argument 'a'"):
        pydemo.collect(b=1)
    with pytest.raises(TypeError, match=r"collect\(\) got multiple values for argument 'a'"):
        pydemo.collect(1, a=2)
    with pytest.raises(TypeError, match=r"tail\(\) missing required argument 'last'"):
        pydemo.tail(1, 2)
    assert pydemo.tail(1, 2, last="x") == (2, "x")
    with pytest.raises(TypeError, match=r"star_count\(\) got an unexpected keyword argument 'x'"):
        pydemo.star_count(x=1)
    with pytest.raises(TypeError, match=r"keyword_names\(\) takes at most 0 positional arguments \(1 given\)"):
        pydemo.keyword_names(1)


def test_kwargs_get_names_of_collecting_parameters():
    # As in Python: `args` and `kwargs` are not keywords that bind the collecting parameters.
    assert pydemo.collect(1, args=2, kwargs=3) == (1, (), 2, {"args": 2, "kwargs": 3})


def test_kwargs_dict_is_fresh_and_args_tuple_holds_the_objects():
    marker = object()
    first = pydemo.collect(0, marker, key=marker)
    second = pydemo.collect(0, key=1)
    assert first[1][0] is marker and first[3]["key"] is marker
    assert first[3] is not second[3]


def test_forward_calls_with_star_arguments():
    assert pydemo.forward(lambda *a, **k: (a, k), 1, 2, x=3) == ((1, 2), {"x": 3})
    assert pydemo.forward(max, 3, 9, 4) == 9


def test_varargs_in_classes():
    bag = Bag(1, 2, x=3, a=4)
    assert bag.made_from == (2, ["a", "x"])
    assert Bag().made_from == (0, [])
    assert bag.mix(1, 2, 3, k=1) == (1, 2, ["k"])
    assert bag.mix(first=7) == (7, 0, [])
    assert bag(1, 2, a=3) == (2, 1)
    assert Bag.count_all(1, 2, 3) == 3
    assert Bag.keywords_of(q=1) == ("Bag", ["q"])

    class Sub(Bag):
        pass

    assert Sub(1, k=2).made_from == (1, ["k"]) and Sub.keywords_of() == ("Sub", [])


# ---- __text_signature__ --------------------------------------------------------------------------------------


def test_function_signatures():
    assert pydemo.add.__text_signature__ == "(a, b)"
    assert str(inspect.signature(pydemo.add)) == "(a, b)"
    assert pydemo.add.__doc__ == "Adds two integers."
    assert str(inspect.signature(pydemo.scale)) == "(value, factor=2.0)"
    assert str(inspect.signature(pydemo.defaults)) == "(a, b=2, c='c')"
    assert str(inspect.signature(pydemo.collect)) == "(a, *args, b=2, **kwargs)"
    assert str(inspect.signature(pydemo.no_args)) == "()"


def test_signature_skips_tokens_and_spells_defaults():
    assert pydemo.with_token.__text_signature__ == "(value, scale=10)"
    assert pydemo.py_last.__text_signature__ == "(a, b=1)"
    assert pydemo.spelled.__text_signature__ == '(a=-1, b=1e-3, c=True, d=3, e="text", f=..., g=7)'
    parameters = inspect.signature(pydemo.spelled).parameters
    assert [parameters[name].default for name in "abcdefg"] == [-1, 0.001, True, 3, "text", ..., 7]


def test_integer_defaults_are_spelled_as_python_reads_them():
    assert pydemo.literal_spellings.__text_signature__ == "(a=7, b=1000, c=-0)"
    parameters = inspect.signature(pydemo.literal_spellings).parameters
    assert [parameters[name].default for name in "abc"] == list(pydemo.literal_spellings()) == [7, 1000, 0]


def test_no_signature_without_a_python_spelling():
    assert pydemo.odd_order.__text_signature__ is None
    assert pydemo.odd_order.__doc__ == "A required parameter after one with a default has no Python spelling: no signature."
    assert pydemo.odd_order(b=3) == -2


def test_functions_without_doc_keep_none():
    assert pydemo.greet.__doc__ is None
    assert pydemo.greet.__text_signature__ == "(name, punctuation=None)"


def test_method_and_constructor_signatures():
    assert str(inspect.signature(pydemo.Point)) == "(x, y=0.0)"
    assert pydemo.Point.__doc__ == "A point in the plane."
    assert str(inspect.signature(Bag.mix)) == "(self, /, first, *rest, **options)"
    assert str(inspect.signature(Bag(1).mix)) == "(first, *rest, **options)"
    assert Bag.__text_signature__ == "(*args, **kwargs)"
    assert Bag.count_all.__text_signature__ == "(*args)"
    assert str(inspect.signature(Bag.keywords_of)) == "(**kwargs)"
    assert str(inspect.signature(Counter.increment)) == "(self, /, times=1)"


def test_class_without_doc_keeps_none():
    assert pydemo.Bare.__doc__ is None and pydemo.Bare.__text_signature__ is None
    assert isinstance(pydemo.Bare(), pydemo.Bare)


# ---- Python names, Result returns, setter docs, comparisons ---------------------------------------------------


def test_functions_named_after_rust_keywords():
    assert pydemo.type.__name__ == "type" and not hasattr(pydemo, "r#type")
    assert pydemo.type(1.5) == "float" and pydemo.type(**{"in": 3}) == "int"
    assert pydemo.match("a", "cat") is True and pydemo.match("z", where="cat") is False
    assert pydemo.match.__text_signature__ == '(pattern, where="")'
    with pytest.raises(TypeError, match=r"type\(\) missing required argument 'in'"):
        pydemo.type()


def test_result_with_own_error_type():
    assert pydemo.parse_count(" 12 ") == 12
    with pytest.raises(ValueError, match="not an integer: invalid digit found in string"):
        pydemo.parse_count("x")
    with pytest.raises(ArithmeticError, match="negative: -3"):
        pydemo.parse_count("-3")
    assert pydemo.parse_item(["1", "22"], 1) == 22
    with pytest.raises(IndexError):
        pydemo.parse_item(["1"], 4)
    with pytest.raises(TypeError):
        pydemo.parse_item([1], 0)
    assert pydemo.parse_all(["1", "2"]) == [1, 2]
    with pytest.raises(ArithmeticError, match="negative: -2"):
        pydemo.parse_all(["1", "-2", "x"])


def test_result_in_class_slots():
    holder = Holder("12")
    assert holder.count() == 12 and hash(holder) == 12
    holder.name = "7"
    assert holder.name == "7"
    with pytest.raises(ValueError, match="not an integer"):
        holder.name = "99999999999999999999"
    with pytest.raises(ValueError, match="not an integer"):
        hash(Holder("abc"))
    with pytest.raises(ArithmeticError, match="negative: -4"):
        Holder("-4")
    assert holder.name == "7"


def test_setter_only_property_keeps_its_doc():
    assert Counter.restart.__doc__ == "A property with a setter and no getter: sets the value and forgets the history."
    assert Holder.name.__doc__ == "The name; a name that is all digits must be a valid count."  # getter has none
    assert Counter.value.__doc__ == "The current value."


def test_richcmp_other_operand_mutably_borrowed_raises():
    counter, other = Counter(1), Counter(1)
    with pytest.raises(RuntimeError, match="already mutably borrowed"):
        counter.apply(lambda c: other.__eq__(c), counter)
    assert other.__eq__(3) is NotImplemented
    assert (other == counter) is True


def test_richcmp_other_operand_that_does_not_convert_is_not_implemented():
    seq = Seq([1, 2, 3])
    assert seq == 3 and seq < 4 and not seq != 3
    # An OverflowError or ValueError from converting `other` is not raised: `==` with unrelated values works.
    assert seq.__eq__(10**30) is NotImplemented and (seq == 10**30) is False
    assert seq.__eq__("3") is NotImplemented and (seq != "3") is True
    assert 10**30 not in [seq] and seq in [10**30, 3]
    with pytest.raises(TypeError):
        seq < 10**30


def test_parameters_named_after_python_keywords_give_no_signature():
    # `in` cannot be spelled in a Python signature: inspect would refuse the whole text.
    assert pydemo.type.__text_signature__ is None
    assert pydemo.type.__doc__.startswith("Named after a Rust keyword")


# ---- re-entrancy depth guard ---------------------------------------------------------------------------------


@pytest.fixture
def depth_limit():
    previous = pydemo._set_depth_limit(2000)
    yield
    pydemo._set_depth_limit(previous)


def nest_reenter(depth):
    return pydemo.reenter(nest_reenter, depth + 1)


def test_depth_counts_nested_trampolines(depth_limit):
    assert pydemo._depth() == 1
    assert pydemo.reenter(lambda _: pydemo._depth(), None) == 2
    assert pydemo.reenter(lambda _: pydemo.reenter(lambda _: pydemo._depth(), None), None) == 3
    assert pydemo._depth() == 1


def test_depth_limit_raises_recursion_error(depth_limit):
    assert pydemo._set_depth_limit(25) == 2000
    reached = []

    def record(depth):
        reached.append(depth)
        return pydemo.reenter(record, depth + 1)

    with pytest.raises(RecursionError, match=r"maximum nesting depth of native calls exceeded \(25\)"):
        record(0)
    assert max(reached) == 25  # record(d) runs under d nested calls
    assert pydemo._depth() == 1  # every level left again
    assert pydemo.reenter(lambda x: x, 5) == 5


def test_depth_is_counted_per_thread(depth_limit):
    pydemo._set_depth_limit(30)
    barrier = threading.Barrier(4, timeout=30)
    results, errors = [], []

    def bottom(depth):
        if depth == 0:
            barrier.wait()
            return pydemo._depth()
        return pydemo.reenter(bottom, depth - 1)

    def work():
        try:
            results.append(bottom(20))
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=work) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not errors and results == [21] * 4


def test_depth_limit_has_a_floor(depth_limit):
    pydemo._set_depth_limit(0)
    assert pydemo._set_depth_limit(2000) == 1


def test_unlimited_recursion_limit_ends_in_recursion_error():
    # On 3.11 nothing else bounds this chain: without the guard it overflows the stack (status 133 or -11).
    script = """
        import sys, pydemo
        sys.setrecursionlimit(1_000_000)
        def recurse(depth):
            return pydemo.apply(recurse, depth + 1)
        try:
            recurse(0)
        except RecursionError:
            print("RecursionError")
    """
    env = dict(os.environ)
    folder = os.path.dirname(pydemo.__file__)
    env["PYTHONPATH"] = os.pathsep.join([folder] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    result = subprocess.run([sys.executable, "-c", textwrap.dedent(script)], env=env, capture_output=True, text=True,
                            timeout=120)
    assert result.returncode == 0, (result.returncode, result.stderr[-2000:])
    assert result.stdout.strip() == "RecursionError"
