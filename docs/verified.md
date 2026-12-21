# Verified cores

Rattle can prove code correct. pyttle can't pass that on to a whole extension module, but you can have the part that
matters proved: put it in a crate without Python, prove that, and call it from a thin module. This is optional, and
nothing about an ordinary module changes if you don't use it.

- [Two crates](#two-crates)
- [First step: memory safety](#first-step-memory-safety)
- [Second step: a contract](#second-step-a-contract)
- [Writing the proof](#writing-the-proof)
- [What you can rely on](#what-you-can-rely-on)
- [Designing a core](#designing-a-core)

This page follows the example [isprime](../examples/isprime/README.md). The set-up of the prover is in
[Building](building.md#proofs).

## Two crates

```text
Python                      isprime.is_prime(97)
your module, unproved       takes the arguments, releases the GIL, calls the core
the core, proved            isprime_core::is_prime
```

Rattle proves nothing about code that foreign code calls, so the module itself can't be proved, nor can `pyttle`. A
proved crate may depend on proved crates only, but any crate may depend on a proved one. In `rattle.toml`:

```toml
[crates.isprime_core]
path = "examples/isprime/core"
proved = true

[crates.isprime]
path = "examples/isprime"
deps = ["pyttle", "isprime_core"]
kind = "pyext"
```

Both backends build the two crates like any other. Building never checks a proof, and says nothing about one.
`python3 tools/prove.py isprime_core` does.

## First step: memory safety

With `proved = true` and nothing else, `tools/prove.py` proves that no function of the crate has undefined behavior.
Ordinary code in the Rust dialect passes without any proof by hand, as long as it has no `unsafe`: strings, vectors,
maps, sorting. This is worth something, since an unproved Rattle build guarantees nothing, even of safe code. But it is
not much: such a function may still panic, run forever or give a wrong answer.

## Second step: a contract

A contract says more. This is all of the core's code:

<!-- from: examples/isprime/core/src/lib.rt -->
```rust
#[total] // @rattle
pub fn is_prime(n: u64) -> bool
    ensures { (result ≡ true) ↔ specs.Prime n } // @rattle
{
    if n < 2 {
        return false;
    }
    let mut divisor = 2;
    while divisor <= n / divisor {
        if n % divisor == 0 {
            return false;
        }
        divisor += 1;
    }
    true
}
```

- `#[total]` says that the function does not panic, and that it ends, whatever `n` is.
- `ensures` relates the result to `specs.Prime`, which is defined in the crate's `specs/Lib.antt`.
- `// @rattle` at the end of a line keeps it out of the rustc build, which knows no contracts.

The definition is written in AnTT, Rattle's proof language, where numbers have no limit and `×`, `⊎` and `→` mean
"and", "or" and "implies":

<!-- from: examples/isprime/core/specs/Lib.antt -->
```antt
-- A prime is above 1, and its only divisors are 1 and itself. `d ∣ n` says that d divides n; × is "and", ⊎ is "or".
abbrev pub Prime : ℕ → Type 0
Prime n = (1 < n) × ((d : ℕ) → d ∣ n → (d ≡ 1) ⊎ (d ≡ n))
```

This is the text to judge. If it says what you mean by "prime", then so does the function. How the function finds out,
and how the proof goes, no longer matter to its users.

## Writing the proof

`python3 tools/prove.py --trial isprime_core` prints each open goal, the facts that may be used for it, and the lines to
paste into `proofs/`. For a crate with a loop there are three parts:

1. `proofs/Lib.antt` names a tactic that tries every goal. It is enough for many functions.
2. `proofs/Invariants.antt` says what each loop keeps true, and a number that decreases each time, so that it ends:

   <!-- from: examples/isprime/core/proofs/Invariants.antt -->
   ```antt
   -- each time around: no number from 2 up to `divisor` divides n
   loop-divisor = λ now. (2 ≤ now.divisor) × ((d : ℕ) → 1 < d → d < now.divisor → ¬ (d ∣ now.n));
   -- this decreases, so the loop ends
   loop-divisor-measure = λ now. now.n - now.divisor;
   ```

3. What the tactic leaves needs a lemma. Here there are three, about 40 lines in all.

Then `python3 tools/prove.py isprime_core` proves the crate from scratch and prints what holds:

```text
prove: isprime_core: PROVED
  Safe: no function of it has undefined behavior, if its arguments meet its `requires`.
  Contracts, stated with the definitions in examples/isprime/core/specs:
    is_prime (examples/isprime/core/src/lib.rt:8): total (does not panic, ends); ensures { (result ≡ true) ↔ specs.Prime n }
  Axioms: none.
  Trusted: the compiler's front end, code generator and executable, and AnTT. The proof is about the code
  that the front end made of the source, not about an extension module (docs/building.md, Proofs).
```

Rattle's [guide](https://github.com/anthropics/rattle/blob/main/rattle/docs/GUIDE.md) and
[reference](https://github.com/anthropics/rattle/blob/main/rattle/docs/REFERENCE.md) teach contracts and proofs, and its
`skills` folder has shorter pages on both.

A proof is about one version of the code. Run `tools/prove.py` again after a change, and expect to change the proof too.

## What you can rely on

If `tools/prove.py` says `PROVED`, then this has been **checked by a proof checker**: the core, as the compiler's front
end translated it into its intermediate code (MIR), has no undefined behavior and keeps its contracts, for every
argument, together with the parts of Rattle's standard library that it uses. No axiom and no gap was allowed.

This is **trusted**, that is, a mistake in it could make the statement false:

| Trusted | Why |
|---|---|
| Rattle's front end | It reads the source and the contracts. Rattle's authors know of programs that it translates wrongly. |
| Rattle's definitions | What MIR means, and what the standard library's contracts say, is stated by hand. |
| the `rattle` executable, with the proof checker in it | It is not itself verified. |
| the contract and `specs/` | They are what you wrote, which may not be what you meant. |
| the machine code | The module is linked with `--unproved`: code generation is not covered by the proof, on either backend. With `--backend shadow` it is rustc that compiles the core. |
| everything else in the process | The unproved layer, pyttle, its C shim, NumPy and Python. Wrong `unsafe` or C code anywhere can overwrite the core's memory. |

And this is **not covered** at all:

- what the layer does with the answer. `isprime.primes` loops over the proved function, and that loop is only tested;
- a `requires` that unproved code does not meet. Nothing checks it, and the function then promises nothing;
- running out of stack or memory, and how long anything takes. `is_prime` ends for every `n`, but that can take ten
  seconds;
- that the module was built from the sources that were proved. The tools do not record it.

So tests stay useful. The proof replaces those that try to find an `n` with a wrong answer, and the tests of the module
check that the layer passes the right numbers on.

A proof is worth no more than its power to fail. The example's README shows a
[change that every test survives](../examples/isprime/README.md#break-it) and the proof does not.

## Designing a core

- **Take and return plain values**: numbers, `bool`, slices, `Vec`, your own structs. Conversions and errors as Python
  exceptions belong in the layer.
- **Avoid `requires`.** Accept every argument, and return an `Option` or a `Result` where there is no answer. If you
  can't, check the condition in the layer before the call, and say so there.
- **Mark functions `#[total]`.** A panic ends the Python process, and this rules it out.
- **Say all that you mean.** `ensures { result ≡ true → specs.Prime n }` also holds of a function that always returns
  `false`. Break the code on purpose, and see that the proof is refused.
- **Keep `unsafe` and floating point out** if you can. Rattle can prove both, with much more work.
- **Release the GIL** around a long call with [`py.allow_threads`](guide/threads.md), as `isprime` does. The core knows
  nothing of it.
