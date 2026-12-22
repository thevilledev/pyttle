# isprime: a proved function behind a thin layer

`isprime.is_prime(n)` runs a function that Rattle has proved correct: for every `n`, it does not panic, it ends, and it
returns `True` exactly if `n` is prime.

There are two crates:

| Crate | What it is | Proved? |
|---|---|---|
| [`core`](core/src/lib.rt), `isprime_core` | the algorithm. No Python, no `unsafe` | yes, with `tools/prove.py` |
| [`src/lib.rt`](src/lib.rt), `isprime` | the Python module: takes the arguments, releases the GIL, calls the core | no, only tested |

What to look at:

- **The contract**, two lines of [`core/src/lib.rt`](core/src/lib.rt) that end in `// @rattle`. rustc never sees them.
- **The specification**, [`core/specs/Lib.antt`](core/specs/Lib.antt): what "prime" means. These two lines, and not the
  proof, are what you have to agree with:

  ```antt
  abbrev pub Prime : ℕ → Type 0
  Prime n = (1 < n) × ((d : ℕ) → d ∣ n → (d ≡ 1) ⊎ (d ≡ n))
  ```

  In words: n is above 1, and every d that divides n is 1 or n.
- **The proof**, [`core/proofs`](core/proofs/Lib.antt). `Invariants.antt` says what the loop keeps true, `Lib.antt` why
  the answer follows. The interesting part: if no number up to the root divides n, none above it does either. You need
  not read it, since the proof checker does.
- **`primes`** in the unproved layer calls the proved function in a loop. Its answers are only as good as its tests.

## Build it

Like any example. No proof is needed or checked:

```sh
python3 tools/pyext.py build isprime
PYTHONPATH=build/py/shadow python3 examples/isprime/demo.py
```

[`demo.py`](demo.py) prints:

<!-- output -->
```text
1 is not prime
2 is prime
91 is not prime
97 is prime
1000000000000037 is prime
18446744073709551615 is not prime
up to 50: 2 3 5 7 11 13 17 19 23 29 31 37 41 43 47
the first three after a million: [1000003, 1000033, 1000037]
```

## Prove it

This needs the Rattle compiler and its library proofs ([set-up](../../docs/building.md#proofs)):

```sh
python3 tools/prove.py isprime_core
```

```text
prove: isprime_core: PROVED
  Safe: no function of it has undefined behavior, if its arguments meet its `requires`.
  Contracts, stated with the definitions in examples/isprime/core/specs:
    is_prime (examples/isprime/core/src/lib.rt:8): total (does not panic, ends); ensures { (result ≡ true) ↔ specs.Prime n }
  Axioms: none.
  Trusted: the compiler's front end, code generator and executable, and AnTT. The proof is about the code
  that the front end made of the source, not about an extension module (docs/building.md, Proofs).
```

## Break it

Write the loop's condition in the way that comes to mind first, in `core/src/lib.rt`:

```rust
while divisor * divisor <= n {
```

The tests still pass. But for the largest primes below 2<sup>64</sup> the product no longer fits into a `u64`, and the
function panics after four billion rounds. The proof fails at once, and names the product:

```text
goal mul-allowed, line 15 : ((2 ^ 64) ≤ (loop-divisor.divisor * loop-divisor.divisor)) → (is_prime-panics_only_if this-call args.n)
...
prove: error: `isprime_core` is NOT PROVED: the step `theorem` failed (status 1)
```

It asks why a product of 2<sup>64</sup> or more could not come up, and there is no answer. (It also complains that the
proof no longer fits the loop's new condition. That alone would not mean that the code is wrong: a proof has to follow
every change of the code, right or wrong.)

`divisor < n / divisor` is refused too. It would take 4, 9 and 25 for primes.

More: [Verified cores](../../docs/verified.md).
