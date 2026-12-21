from polynomial import Poly

p = Poly(1, 0, 2)  # 1 + 2 x**2
print(p, "has degree", p.degree)
print("p(3) =", p(3))
print("p + 1 =", p + 1)
print("3 * p =", 3 * p)
print("p * p =", p * p)
print("p' =", p.derivative())
print("coefficients:", list(p), "of x**2:", p[2])
print("roots 1 and 2:", Poly.from_roots([1, 2]))
print(p == Poly(1, 0, 2, 0), p == "p")


class Named(Poly):
    """A Python subclass: extra behaviour in Python, arithmetic in native code."""

    def show(self, name):
        return f"{name}(x) = " + " + ".join(f"{c:g} x**{i}" for i, c in enumerate(self) if c)


print(Named(1, 0, 2).show("p"))

try:
    p + "one"
except TypeError as error:
    print("TypeError:", error)
