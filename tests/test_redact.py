from tokward.redact import clear, redact, register, scoped


def test_redact_replaces_longest_first():
    register("abc")
    register("abcdef")
    assert redact("x abcdef y abc") == "x *** y ***"


def test_clear_forgets_values():
    register("secret")
    clear()
    assert redact("secret") == "secret"


def test_a_value_inside_a_token_name_does_not_show_there():
    register("reader")
    names = ["db_reader_x", "db_reader"]
    assert redact("db_reader_x: reader, db_reader", names) == "db_reader_x: ***, db_reader"


def test_a_value_that_contains_a_token_name_is_masked_whole():
    register("svc-12345")
    assert redact("svc: svc-12345", ["svc"]) == "svc: ***"


def test_scoped_forgets_only_what_was_registered_inside():
    register("outer")
    with scoped():
        register("inner")
        register("outer")
    assert redact("outer inner") == "*** inner"
