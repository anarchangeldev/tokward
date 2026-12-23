/* tok login snippet (tokward/login.py renders it into one line: no line comments, every
   statement ends with a semicolon). Returns only a status word, never a value. */
await (async () => {
  const PORT = __TOK_PORT__, CODE = __TOK_CODE__, PREFIX = __TOK_PATH__;
  const OWN = "http://127.0.0.1:" + PORT;
  const SVC = OWN + "/__tok_login/";
  const segments = (p) => p.split("/").filter(Boolean);
  const want = segments(PREFIX), have = segments(location.pathname);
  if (want.some((s, i) => have[i] !== s)) { return "wrong-page"; }
  const visible = (el) => !!el && el.offsetParent !== null && !el.disabled;
  const setValue = (el, v) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(el, v);
    el.dispatchEvent(new Event("input", {bubbles: true}));
    el.dispatchEvent(new Event("change", {bubbles: true}));
  };
  const fill = (a) => {
    if (!a || a.error) { return a && a.error === "refused: expired" ? "expired" : (a ? a.error : "unreachable"); }
    const pw = a.password_field ? document.querySelector(a.password_field)
      : (() => { const all = [...document.querySelectorAll("input[type=password]")].filter(visible);
                 return all.length === 1 ? all[0] : null; })();
    if (!pw) { return "no-password-field"; }
    const form = pw.form;
    const user = a.user_field ? document.querySelector(a.user_field)
      : [...(form ? form.querySelectorAll("input") : document.querySelectorAll("input"))]
          .filter((el) => ["text", "email"].includes(el.type) && visible(el)
                  && (el.compareDocumentPosition(pw) & Node.DOCUMENT_POSITION_FOLLOWING))
          .pop();
    if (!user) { return "no-username-field"; }
    setValue(user, a.username);
    setValue(pw, a.password);
    a.password = "";
    const button = a.submit ? document.querySelector(a.submit)
      : (form ? form.querySelector("button[type=submit], input[type=submit]") : null);
    if (!button && !form) { return "no-submit"; }
    /* A native GET submission would put the password into the URL: let the page's own
       handlers run first (this listener is on window, so it runs last) and stop it there. */
    let leaked = false;
    const guard = (e) => {
      if (e.target === form && !e.defaultPrevented && String(form.method || "get").toLowerCase() !== "post") {
        e.preventDefault();
        leaked = true;
      }
    };
    if (form) { window.addEventListener("submit", guard); }
    try { if (button) { button.click(); } else { form.requestSubmit(); } }
    finally { if (form) { window.removeEventListener("submit", guard); } }
    return leaked ? "get-form" : "filled";
  };
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
  let state = "granted";
  if (!local) {
    try { state = (await navigator.permissions.query({name: "loopback-network"})).state; } catch (e) { state = "granted"; }
  }
  if (state === "granted") {
    try {
      const r = await fetch(SVC + "fill", {method: "POST", headers: {"content-type": "application/json"},
                                           body: JSON.stringify({code: CODE}), signal: AbortSignal.timeout(5000)});
      return fill(await r.json());
    } catch (e) { return "unreachable"; }
  }
  if (state === "prompt") { fetch(SVC + "probe", {method: "POST"}).catch(() => {}); }
  const old = document.getElementById("__tok_login_btn");
  if (old) { old.remove(); }
  const b = document.createElement("button");
  b.id = "__tok_login_btn";
  b.type = "button";
  b.textContent = "tok login";
  b.style.cssText = "position:fixed;top:8px;left:8px;z-index:2147483647;padding:10px 14px;font:16px sans-serif";
  window.__tokLogin = "waiting";
  let opened = false;
  b.addEventListener("click", () => {
    if (opened) { return; }
    const w = window.open(SVC + "popup", "__tok_login", "width=360,height=200");
    if (!w) { window.__tokLogin = "popup-blocked"; return; }
    opened = true;
    const onMessage = (e) => {
      if (e.origin !== OWN || e.source !== w || !e.data) { return; }
      if (e.data.tokLoginReady) { w.postMessage({tokLoginCode: CODE}, OWN); }
      else if (e.data.tokLogin) {
        window.removeEventListener("message", onMessage);
        b.remove();
        window.__tokLogin = fill(e.data.tokLogin);
      }
    };
    window.addEventListener("message", onMessage);
  });
  document.body.appendChild(b);
  return "click: #__tok_login_btn";
})()
