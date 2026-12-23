# login — signing an agent in to a web page

`tok login` lets an agent sign in to a web UI in Chrome (Claude in Chrome) without seeing
or typing the password. Record the login page once, as a `web-login` expose; one token can
have any number of them:

    tok edit NAME meta.username=test-user
    tok expose add NAME web-login url='https://login.*.example.com/login'

Then the agent, on the login page, runs:

    tok login --url https://login.demo.example.com/login

tok arms a one-shot service on 127.0.0.1 and prints one line of JavaScript, the snippet. The
agent runs it on the page (Claude in Chrome `javascript_tool`). The page gets the username
and password from the service, fills the form and submits it. The snippet returns only a
status word:

    filled              signed in (the form was submitted)
    click: SELECTOR     click that button (computer left_click), then read
                        window.__tokLogin for the result; if the page has moved
                        on, the form was submitted
    wrong-page          the page is not the one tok login was armed for
    no-password-field   no visible password field: set password_field= on the expose
    no-username-field   no username field before it: set user_field=
    no-submit           no form and no submit= selector to click
    get-form            the form would send the password in the URL (method GET,
                        no script took over): tok stopped it; set submit= to the
                        button the page's own script handles
    popup-blocked       Chrome blocked the popup: click the button again
    refused: REASON     the service refused (code, origin, used, expired)
    expired             the service is gone; run tok login again
    unreachable         the page cannot reach 127.0.0.1

The service accepts one page origin (the one in --url), one fill, and lives --ttl seconds
(default 60). Every arm, fill and refusal is in the audit.

**Chrome asks once per site.** A public page calling 127.0.0.1 needs Chrome's "local network"
permission. The first time, the snippet asks Chrome for it and meanwhile offers the button:
after you allow the site once, later logins on it need no click.

**Not in the desktop app's built-in browser:** it lets no public page reach 127.0.0.1. Sign in
there once yourself; it keeps the session.

**Limits.** A script on the page, or an agent that wants to, can read the filled field, and
the one-time code is in the agent's transcript. It is a safeguard, not a lock: give agents
test accounts. In an agent session tok refuses to add or remove `web-login` exposes and to
change the username of a token that has one.

See `tok explain expose.web-login` for the arguments.
