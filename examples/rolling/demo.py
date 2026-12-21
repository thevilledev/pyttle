import numpy as np

import rolling

x = np.array([1.0, 2.0, 6.0, 3.0, 0.0])

native = rolling.moving_average(x, 2)
print(type(native).__name__, memoryview(native).format, memoryview(native).shape)
smooth = np.asarray(native)  # a view of the native vector, not a copy
print(smooth)

rolling.rescale(x, high=10)  # in place
print(x)

table = np.arange(6.0).reshape(3, 2)
print(np.asarray(rolling.column_means(table)))
print(rolling.largest(np.array([3, 7, 5])), rolling.largest(np.float32([0.5, 0.25])))

for call in (
    lambda: rolling.moving_average(x, 9),
    lambda: rolling.moving_average(np.arange(3), 2),
    lambda: rolling.moving_average(x[::2], 2),
    lambda: rolling.largest(np.array([True])),
):
    try:
        call()
    except Exception as error:
        print(f"{type(error).__name__}: {error}")
