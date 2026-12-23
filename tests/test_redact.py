from tokward.redact import clear, redact, register


def test_redact_replaces_longest_first():
    register("abc")
    register("abcdef")
    assert redact("x abcdef y abc") == "x *** y ***"


def test_clear_forgets_values():
    register("secret")
    clear()
    assert redact("secret") == "secret"
