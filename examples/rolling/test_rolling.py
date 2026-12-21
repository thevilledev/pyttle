import array
import gc

import pytest

import rolling


def test_without_numpy():
    """Any exporter of the buffer protocol will do."""
    result = rolling.moving_average(array.array("d", [1, 2, 6, 3]), 2)
    assert memoryview(result).tolist() == [1.5, 4.0, 4.5]
    assert rolling.largest(array.array("i", [3, 7, 5])) == 7.0


def test_moving_average():
    np = pytest.importorskip("numpy")
    x = np.random.default_rng(1).random(1000)
    expected = np.convolve(x, np.ones(7) / 7, mode="valid")
    assert np.allclose(np.asarray(rolling.moving_average(x, 7)), expected)
    assert np.array_equal(np.asarray(rolling.moving_average(x, 1)), x)
    for window in (0, 1001):
        with pytest.raises(ValueError, match="window must be 1 to 1000"):
            rolling.moving_average(x, window)


def test_the_array_outlives_its_owner():
    np = pytest.importorskip("numpy")
    view = np.asarray(rolling.moving_average(np.ones(100), 2))
    gc.collect()
    assert view.sum() == 99.0
    view[0] = 5.0  # it is writable
    assert view[0] == 5.0


def test_rescale_works_in_place():
    np = pytest.importorskip("numpy")
    x = np.array([2.0, 4.0, 3.0])
    assert rolling.rescale(x) is None
    assert x.tolist() == [0.0, 1.0, 0.5]
    rolling.rescale(x, low=-1, high=1)
    assert x.tolist() == [-1.0, 1.0, 0.0]
    x.flags.writeable = False
    with pytest.raises(ValueError, match="read-only"):
        rolling.rescale(x)


def test_column_means():
    np = pytest.importorskip("numpy")
    table = np.random.default_rng(2).random((50, 3))
    assert np.allclose(np.asarray(rolling.column_means(table)), table.mean(axis=0))
    assert np.asarray(rolling.column_means(np.empty((0, 2)))).shape == (2,)
    assert np.asarray(rolling.column_means(np.empty((2, 0)))).shape == (0,)
    with pytest.raises(ValueError, match="expected 2 dimensions, got 1"):
        rolling.column_means(np.ones(3))


def test_what_a_typed_buffer_refuses():
    np = pytest.importorskip("numpy")
    with pytest.raises(TypeError, match="expected float64"):
        rolling.moving_average(np.arange(5), 2)
    with pytest.raises(ValueError, match="C-contiguous"):
        rolling.moving_average(np.arange(10.0)[::2], 2)
    with pytest.raises(TypeError):
        rolling.moving_average([1.0, 2.0], 2)  # a list exports no buffer


def test_dtype_at_run_time():
    np = pytest.importorskip("numpy")
    for dtype in ("float64", "float32", "int64", "int32"):
        assert rolling.largest(np.array([1, 9, 4], dtype=dtype)) == 9.0
    with pytest.raises(TypeError, match="unsupported dtype uint8"):
        rolling.largest(np.zeros(2, dtype="uint8"))
    with pytest.raises(ValueError, match="empty"):
        rolling.largest(np.empty(0))
