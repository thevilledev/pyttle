from concurrent.futures import ThreadPoolExecutor

import pytest

import isprime


def sieve(stop):
    composite = {multiple for n in range(2, stop) for multiple in range(2 * n, stop, n)}
    return [n for n in range(2, stop) if n not in composite]


def test_small_numbers():
    expected = sieve(3000)
    assert [n for n in range(3000) if isprime.is_prime(n)] == expected
    assert isprime.primes(0, 3000) == expected


def test_squares_of_primes():
    """The last divisor that the loop has to try is the root itself."""
    for p in (2, 3, 5, 7, 997, 65521):
        assert isprime.is_prime(p) and not isprime.is_prime(p * p)


def test_the_largest_arguments():
    assert not isprime.is_prime(2**64 - 1)
    assert not isprime.is_prime(2**63)


def test_primes_is_half_open_and_limited():
    assert isprime.primes(7, 11) == [7]
    assert isprime.primes(7, 7) == isprime.primes(9, 3) == []
    assert isprime.primes(2**64 - 10, 2**64 - 1) == []
    with pytest.raises(ValueError, match="at most 10 million"):
        isprime.primes(0, 10_000_001)


def test_arguments():
    for wrong in (-1, 2**64):
        with pytest.raises(OverflowError):
            isprime.is_prime(wrong)
    with pytest.raises(TypeError):
        isprime.is_prime(7.0)


def test_many_python_threads_at_once():
    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(isprime.is_prime, [10**9 + 7] * 8)) == [True] * 8
