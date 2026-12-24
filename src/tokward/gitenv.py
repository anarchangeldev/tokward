"""The environment for every git that tok runs.

A git hook, an IDE or a wrapper script exports variables that move git to another repository
or config (GIT_DIR, GIT_COMMON_DIR, GIT_CONFIG, GIT_CONFIG_COUNT), forbid a transport
(GIT_ALLOW_PROTOCOL) or write the traffic, credentials included, to a file (GIT_TRACE_CURL
with GIT_TRACE_REDACT=0). So only the listed GIT_* variables pass through.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping

# Reaching a server behind a company proxy or CA, and which global config file is in use.
_KEEP = re.compile(r"^GIT_(SSL_\w+|HTTP_\w+|PROXY_\w+|CONFIG_GLOBAL|CONFIG_NOSYSTEM)$")


def clean(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    env = os.environ if environ is None else environ
    return {k: v for k, v in env.items() if not k.startswith("GIT_") or _KEEP.match(k)}
