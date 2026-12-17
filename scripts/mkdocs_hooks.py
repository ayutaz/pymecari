"""mkdocs hook for the API reference site (mkdocs.yml).

Pages under docs/ link to files outside it (``../README.md``, ``../examples/...``) so
that they work on GitHub. On the site those targets do not exist, so this hook
points such links at the files in the repository instead.
"""

from __future__ import annotations

import posixpath
import re
from typing import Any

REPO_BLOB = "https://github.com/ayutaz/pymecari/blob/develop/"
_LINK = re.compile(r"\]\((\.\./[^)\s]+)\)")


def on_page_markdown(markdown: str, page: Any, **_: Any) -> str:
    base = posixpath.dirname("docs/" + page.file.src_uri)

    def repl(m: re.Match[str]) -> str:
        target = posixpath.normpath(posixpath.join(base, m.group(1)))
        if target.startswith("docs/"):
            return m.group(0)
        return f"]({REPO_BLOB}{target})"

    return _LINK.sub(repl, markdown)
