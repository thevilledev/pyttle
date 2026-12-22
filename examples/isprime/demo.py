import isprime

for n in (1, 2, 91, 97, 10**15 + 37, 2**64 - 1):
    print(n, "is prime" if isprime.is_prime(n) else "is not prime")

print("up to 50:", *isprime.primes(0, 50))
print("the first three after a million:", isprime.primes(10**6, 10**6 + 100)[:3])
