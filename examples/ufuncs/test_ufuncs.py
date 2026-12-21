from concurrent.futures import ThreadPoolExecutor

import pytest

np = pytest.importorskip("numpy")

import ufuncs  # noqa: E402


@pytest.mark.parametrize("name, inputs, types", [("smoothstep", 1, "d->d"), ("lerp", 3, "ddd->d")])
def test_they_are_ufuncs(name, inputs, types):
    function = getattr(ufuncs, name)
    assert type(function) is np.ufunc
    assert (function.__name__, function.nin, function.nout, function.types) == (name, inputs, 1, [types])
    assert function.__doc__


def test_values():
    x = np.linspace(-1, 2, 10001)
    t = np.clip(x, 0, 1)
    assert np.allclose(ufuncs.smoothstep(x), t * t * (3 - 2 * t), rtol=1e-15, atol=0)
    assert ufuncs.smoothstep(0.5) == 0.5
    a, b, t = np.random.default_rng(3).random((3, 1000))
    assert np.array_equal(ufuncs.lerp(a, b, t), a + (b - a) * t)


def test_strides_shapes_and_broadcasting():
    x = np.arange(20.0) / 20
    whole = ufuncs.smoothstep(x)
    assert np.array_equal(ufuncs.smoothstep(x[::-3]), whole[::-3])
    assert np.array_equal(ufuncs.smoothstep(x.reshape(4, 5).T), whole.reshape(4, 5).T)
    assert ufuncs.smoothstep(np.empty((0, 3))).shape == (0, 3)
    assert ufuncs.lerp(np.zeros((2, 1)), 1.0, np.zeros(3)).shape == (2, 3)


def test_unaligned_items():
    raw = np.zeros(8 * 50 + 1, dtype=np.uint8)
    x = raw[1:].view(np.float64)
    x[:] = np.arange(50.0) / 50
    assert np.array_equal(ufuncs.smoothstep(x), ufuncs.smoothstep(x.copy()))


def test_out_where_and_casting():
    out = np.full(3, -1.0)
    assert ufuncs.lerp(0, 2, [0.5, 1, 1], out=out, where=[True, True, False]) is out
    assert out.tolist() == [1.0, 2.0, -1.0]
    assert ufuncs.smoothstep(np.arange(2)).tolist() == [0.0, 1.0]
    with pytest.raises(TypeError):
        ufuncs.smoothstep("x")


def test_threads():
    x = np.linspace(0, 1, 200_000)
    expected = ufuncs.smoothstep(x)
    with ThreadPoolExecutor(4) as pool:
        assert all(np.array_equal(y, expected) for y in pool.map(ufuncs.smoothstep, [x] * 8))
