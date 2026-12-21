import hello

print(hello.greet("Rattle"))
print(hello.greet(name="you", punctuation="?"))
print(hello.word_counts("to be or not to be"))
print(hello.mean(1, 2.5, 4))
print(hello.parse_config("width = 80\nheight = 24"))

for call in (
    lambda: hello.greet(3),
    lambda: hello.greet(),
    lambda: hello.mean(),
    lambda: hello.parse_config("width 80"),
    lambda: hello.parse_config("width = wide"),
    lambda: hello.first_line("no/such/file"),
):
    try:
        call()
    except Exception as error:
        print(f"{type(error).__name__}: {error}")
