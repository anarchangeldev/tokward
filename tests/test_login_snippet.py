"""The JavaScript snippet `tok login` prints."""

import json
import shutil
import subprocess

import pytest

from tokward.login import render_snippet

CODE = "c0de-0123456789abcdef-xyz"


def test_snippet_is_one_line():
    assert "\n" not in render_snippet(51234, CODE, "/auth/login")


def test_snippet_contains_port_code_path():
    s = render_snippet(51234, CODE, "/auth/login")
    assert "51234" in s and f'"{CODE}"' in s and '"/auth/login"' in s


def test_snippet_has_no_placeholder_left():
    assert "__TOK_" not in render_snippet(51234, CODE, "")


def test_snippet_quotes_path_safely():
    s = render_snippet(1, CODE, '/a"b')
    assert '"/a\\"b"' in s


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_snippet_parses(tmp_path):
    js = tmp_path / "s.js"
    js.write_text("(async () => { return " + render_snippet(51234, CODE, "/x") + " })();\n")
    r = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# A minimal fake DOM for node: one form with a username and a password field.
HARNESS = r"""
class Event { constructor(type) { this.type = type; } }
globalThis.Event = Event;
globalThis.Node = {DOCUMENT_POSITION_FOLLOWING: 4};
class HTMLInputElement {
  constructor(type, idx) { this.type = type; this.idx = idx; this._v = ""; this.offsetParent = {};
                           this.disabled = false; }
  get value() { return this._v; }
  set value(v) { this._v = v; }
  dispatchEvent(e) {}
  compareDocumentPosition(o) { return o.idx > this.idx ? 4 : 2; }
}
globalThis.HTMLInputElement = HTMLInputElement;
const user = new HTMLInputElement("text", 1), pw = new HTMLInputElement("password", 2);
const submitListeners = [];
const form = {method: CFG.method, submitted: false, querySelectorAll: () => [user, pw],
              querySelector: () => null,
              requestSubmit() {
                const e = {target: form, defaultPrevented: CFG.jsHandler === true,
                           preventDefault() { this.defaultPrevented = true; }};
                submitListeners.forEach((f) => f(e));
                if (!e.defaultPrevented) { this.submitted = true; }
              }};
user.form = form; pw.form = form;
let button = null;
globalThis.document = {
  querySelectorAll: (s) => s === "input[type=password]" ? [pw] : [user, pw],
  querySelector: () => null, getElementById: () => null,
  createElement: () => ({style: {}, listeners: [], remove() {},
    addEventListener(t, f, o) { this.listeners.push([f, o]); },
    click() { const ls = this.listeners; this.listeners = ls.filter(([, o]) => !(o && o.once));
              ls.forEach(([f]) => f()); }}),
  body: {appendChild(b) { button = b; }},
};
globalThis.window = globalThis;
globalThis.location = {hostname: "example.com", pathname: "/login"};
Object.defineProperty(globalThis, "navigator", {value: {permissions: {query: async () => ({state: CFG.state})}}});
globalThis.fetch = async () => ({json: async () => ({username: "u", password: "p", user_field: "",
                                                    password_field: "", submit: ""})});
let opens = 0;
globalThis.open = () => { opens++; return opens <= CFG.blocked ? null : {postMessage() {}}; };
globalThis.addEventListener = (t, f) => { if (t === "submit") { submitListeners.push(f); } };
globalThis.removeEventListener = (t, f) => {
  const i = submitListeners.indexOf(f); if (i >= 0) { submitListeners.splice(i, 1); } };
"""


def _run(tmp_path, *, method="post", state="granted", blocked=0, clicks=0, js_handler=False):
    cfg = json.dumps({"method": method, "state": state, "blocked": blocked,
                      "jsHandler": js_handler})
    body = ("(async () => { const CFG = " + cfg + ";" + HARNESS
            + "const r = " + render_snippet(51234, CODE, "/login") + ";"
            + "for (let i = 0; i < " + str(clicks) + "; i++) { button.click(); }"
            + "console.log(JSON.stringify({r, submitted: form.submitted, opens, pw: pw.value,"
            + " status: globalThis.__tokLogin})); })();")
    js = tmp_path / "run.js"
    js.write_text(body)
    out = subprocess.run(["node", str(js)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not available")


@needs_node
def test_snippet_fills_and_submits_post_form(tmp_path):
    res = _run(tmp_path)
    assert res["r"] == "filled" and res["submitted"] and res["pw"] == "p"


@needs_node
def test_snippet_never_submits_get_form(tmp_path):
    res = _run(tmp_path, method="get")
    assert res["r"] == "get-form" and not res["submitted"]


@needs_node
def test_snippet_submits_get_form_handled_by_script(tmp_path):
    res = _run(tmp_path, method="get", js_handler=True)
    assert res["r"] == "filled"


@needs_node
def test_button_works_again_after_popup_blocked(tmp_path):
    res = _run(tmp_path, state="denied", blocked=1, clicks=2)
    assert res["r"] == "click: #__tok_login_btn"
    assert res["opens"] == 2
