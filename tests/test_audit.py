import json
import os
import stat
import threading

from tokward.audit import AuditLog, VerifyResult, current_actor
from tokward.redact import register


def _log(tmp_path):
    return AuditLog(tmp_path / "audit.log")


def test_chain_and_verify_ok(tmp_path):
    log = _log(tmp_path)
    a = log.append("add", token="x", fingerprint="f1")
    b = log.append("get", token="x")
    assert a["prev"] == "genesis" and b["prev"] == a["hash"]
    assert log.verify() == VerifyResult(True, 2, None, None)


def test_record_shape_and_perms(tmp_path):
    log = _log(tmp_path)
    rec = log.append("add", token="x", fingerprint="f1", actor="bob")
    assert set(rec) == {"ts", "actor", "action", "token", "fingerprint", "result",
                        "details", "prev", "hash"}
    assert rec["ts"].endswith("Z") and rec["actor"] == "bob"
    assert rec["result"] == "ok" and rec["details"] == {}
    assert stat.S_IMODE((tmp_path / "audit.log").stat().st_mode) == 0o600
    assert (tmp_path / "audit.log.lock").exists()


def test_verify_missing_and_empty(tmp_path):
    log = _log(tmp_path)
    assert log.verify() == VerifyResult(True, 0, None, None)
    (tmp_path / "audit.log").write_text("")
    assert log.verify() == VerifyResult(True, 0, None, None)
    assert log.read() == []


def test_verify_finds_first_tampered_record(tmp_path):
    log = _log(tmp_path)
    for i in range(3):
        log.append("get", token=f"t{i}")
    p = tmp_path / "audit.log"
    lines = p.read_text().splitlines()
    lines[1] = lines[1].replace('"t1"', '"tX"')
    p.write_text("\n".join(lines) + "\n")
    r = log.verify()
    assert (r.ok, r.first_bad, r.reason) == (False, 2, "hash mismatch")


def test_verify_detects_deleted_record(tmp_path):
    log = _log(tmp_path)
    for i in range(3):
        log.append("get", token=f"t{i}")
    p = tmp_path / "audit.log"
    lines = p.read_text().splitlines()
    del lines[1]
    p.write_text("\n".join(lines) + "\n")
    r = log.verify()
    assert (r.ok, r.first_bad, r.reason) == (False, 2, "broken chain")


def test_verify_invalid_json_and_blank_middle(tmp_path):
    log = _log(tmp_path)
    for i in range(3):
        log.append("get", token=f"t{i}")
    p = tmp_path / "audit.log"
    lines = p.read_text().splitlines()
    p.write_text("\n".join([lines[0], "{nope", lines[2]]) + "\n")
    assert (log.verify().first_bad, log.verify().reason) == (2, "invalid json")
    p.write_text("\n".join([lines[0], "", lines[2]]) + "\n")
    assert (log.verify().first_bad, log.verify().reason) == (2, "invalid json")
    p.write_text("\n".join(lines) + "\n\n")  # trailing blank line is fine? only one newline
    assert log.verify().ok is False  # a second empty line is a real empty line


def test_verify_trailing_newline_ok(tmp_path):
    log = _log(tmp_path)
    log.append("get")
    assert (tmp_path / "audit.log").read_text().endswith("\n")
    assert log.verify().ok


def test_actor_from_env(monkeypatch):
    monkeypatch.setenv("TOK_ACTOR", "claude")
    assert current_actor() == "claude"
    monkeypatch.delenv("TOK_ACTOR")
    monkeypatch.setenv("USER", "alice")
    assert current_actor() == "alice"
    monkeypatch.delenv("USER")
    assert current_actor() == "unknown"


def test_default_actor_used(tmp_path, monkeypatch):
    monkeypatch.setenv("TOK_ACTOR", "claude")
    assert _log(tmp_path).append("get")["actor"] == "claude"


def test_details_are_redacted(tmp_path):
    register("SECRETVALUE123")
    log = _log(tmp_path)
    rec = log.append("error", details={"msg": "bad SECRETVALUE123",
                                       "l": ["SECRETVALUE123", {"k": "x SECRETVALUE123"}], "n": 3})
    assert "SECRETVALUE123" not in (tmp_path / "audit.log").read_text()
    assert rec["details"]["n"] == 3
    assert log.verify().ok


def test_read_filters_by_token_and_skips_invalid(tmp_path):
    log = _log(tmp_path)
    log.append("add", token="a")
    log.append("add", token="b")
    log.append("get", token="a")
    with open(tmp_path / "audit.log", "a") as f:
        f.write("garbage\n")
    assert [r["action"] for r in log.read("a")] == ["add", "get"]
    assert len(log.read()) == 3


def test_concurrent_appends_keep_chain(tmp_path):
    log = _log(tmp_path)

    def work():
        for _ in range(10):
            log.append("get", token="x")

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert log.verify() == VerifyResult(True, 40, None, None)


def test_append_after_corrupt_last_line_still_writes(tmp_path):
    log = _log(tmp_path)
    log.append("get")
    with open(tmp_path / "audit.log", "a") as f:
        f.write("garbage\n")
    log.append("get")
    r = log.verify()
    assert not r.ok and r.first_bad == 2 and r.reason == "invalid json"
    assert json.loads((tmp_path / "audit.log").read_text().splitlines()[-1])["action"] == "get"
    assert os.path.exists(tmp_path / "audit.log")


def test_append_after_partial_line_without_newline(tmp_path):
    log = _log(tmp_path)
    log.append("get")
    with open(tmp_path / "audit.log", "ab") as f:
        f.write(b'{"partial')
    new = log.append("copy", token="x")
    assert new["prev"] == "corrupt"
    assert [r["action"] for r in log.read()] == ["get", "copy"]
    r = log.verify()
    assert (r.ok, r.first_bad, r.reason) == (False, 2, "invalid json")


def test_invalid_utf8_does_not_crash(tmp_path):
    log = _log(tmp_path)
    for i in range(3):
        log.append("get", token=f"t{i}")
    p = tmp_path / "audit.log"
    lines = p.read_bytes().split(b"\n")
    lines[1] = b"\xff\xfe\x80garbage"
    p.write_bytes(b"\n".join(lines))
    r = log.verify()
    assert (r.ok, r.first_bad, r.reason) == (False, 2, "invalid json")
    assert len(log.read()) == 2


def test_int_keys_in_details_verify_ok(tmp_path):
    log = _log(tmp_path)
    log.append("get", details={2: "a", 10: "b"})
    assert log.verify().ok
