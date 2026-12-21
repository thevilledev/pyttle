import numpy as np

import ufuncs

print(type(ufuncs.smoothstep), ufuncs.lerp.nin, ufuncs.lerp.types)
print(ufuncs.smoothstep(np.linspace(-0.5, 1.5, 5)))
print(ufuncs.smoothstep(0.25))

# What NumPy gives every ufunc: broadcasting, casting, out=, where= and dtype rules.
print(ufuncs.lerp([[0], [10]], 20, [0.0, 0.5, 1.0]))
out = np.zeros(3)
ufuncs.lerp(1, 2, [0.5, 0.5, 0.5], out=out, where=[True, False, True])
print(out)
