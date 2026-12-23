"""Whole-word token name matching shared by file-ref, run-ref and rename."""

from tokward.builtin._words import names, replace_name


def test_names_whole_word_only():
    assert names('X="${X:-app-local}"', "app-local")
    assert not names("app-local-password", "app-local")
    assert not names("my_svc", "svc") and not names("svc2", "svc")
    assert names("tok run svc=SVC_TOKEN", "svc")
    assert not names("tok run SVC=x", "svc")  # case-sensitive
    assert not names("my-svc", "svc") and names("name svc- end", "svc")


def test_replace_name_whole_word_only():
    assert replace_name("svc=A svc-other svc", "svc", "new") == "new=A svc-other new"
