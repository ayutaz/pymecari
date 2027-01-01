"""mkdocs hook for the API reference site (mkdocs.yml).

Pages under docs/ link to files outside it (``../README.md``, ``../examples/...``) so
that they work on GitHub. On the site those targets do not exist, so this hook
points such links at the files in the repository instead.
"""

from __future__ import annotations

import json
import posixpath
import re
from pathlib import Path
from typing import Any

from mkdocs.plugins import event_priority

REPO_BLOB = "https://github.com/ayutaz/pymecari/blob/main/"
_LINK = re.compile(r"\]\((\.\./[^)\s]+)\)")


def on_page_markdown(markdown: str, page: Any, **_: Any) -> str:
    base = posixpath.dirname("docs/" + page.file.src_uri)

    def repl(m: re.Match[str]) -> str:
        target = posixpath.normpath(posixpath.join(base, m.group(1)))
        if target.startswith("docs/"):
            return m.group(0)
        return f"]({REPO_BLOB}{target})"

    return _LINK.sub(repl, markdown)


# Material loads the search index relative to its configured base. Keep the UI
# and the results in the same language, even when terms occur in both versions.
_MATERIAL_CONFIG = re.compile(r'(<script id="__config" type="application/json">)(.*?)(</script>)')


def on_post_page(output: str, page: Any, config: Any, **_: Any) -> str:
    # Material treats each alternate URL as a site root and tries to fetch
    # a sitemap under every article. The shared sitemap already lists both
    # hreflangs. Use the direct header links instead of that click handler.
    output = re.sub(r'<link rel="alternate" href="[^"]+" hreflang="(?:en|ja)">', "", output)
    if config.theme["language"] != "ja":
        return output

    def localize(match: re.Match[str]) -> str:
        data = json.loads(match[2])
        data["base"] = posixpath.join(data["base"], "ja/")
        return match[1] + json.dumps(data) + match[3]

    return _MATERIAL_CONFIG.sub(localize, output, count=1)


def _check_translations(items: list[Any], docs: Path) -> None:
    # Archived evidence outside the navigation stays in its original language.
    for item in items:
        for target in item.values():
            if isinstance(target, list):
                _check_translations(target, docs)
            elif target.endswith(".md"):
                source = docs / target
                for path in (source, source.with_suffix(".ja.md")):
                    if not path.is_file():
                        raise RuntimeError(f"Missing guide: {path.relative_to(docs)}")


@event_priority(-120)
def on_post_build(config: Any, **_: Any) -> None:
    # The i18n plugin builds the second language recursively, then merges search.
    if config.plugins["i18n"].building:
        return
    _check_translations(config.nav, Path(config.docs_dir))
    root = Path(config.site_dir)
    index = root / "search/search_index.json"
    data = json.loads(index.read_text(encoding="utf-8"))
    for language, prefix in (("en", ""), ("ja", "ja/")):
        rows = [
            {**row, "location": row["location"].removeprefix(prefix)}
            for row in data["docs"]
            if row["location"].startswith("ja/") == bool(prefix)
        ]
        if not rows:
            raise RuntimeError(f"No {language} search results")
        target = root / prefix / "search/search_index.json"
        target.parent.mkdir(exist_ok=True)
        target.write_text(json.dumps({**data, "docs": rows}, ensure_ascii=False), encoding="utf-8")
        card = f"illustrations/share-{language}.png"
        if not (root / card).is_file():
            raise RuntimeError(f"Missing social image: {card}")
        for stem in ("index", "BENCHMARKS", "benchmarks/v0.6.0"):
            name = stem if stem == "index" or not config.use_directory_urls else stem + "/index"
            page = root / prefix / (name + ".html")
            html = page.read_text(encoding="utf-8")
            for marker in (
                f'<html lang="{language}"',
                'class="language-switch"',
                card,
                'property="og:title"',
                'name="twitter:card"',
            ):
                if marker not in html:
                    raise RuntimeError(f"{page.relative_to(root)} missing {marker}")
