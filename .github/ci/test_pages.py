"""Cover the deployment decision as well as the two workflow consumers."""

# ruff: noqa: PT009 - standard library test runner on hosted images
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pages
import scope


class PagesTest(unittest.TestCase):
    def test_pending_never_falls_back_to_previous_release(self):
        old = "## [0.6.0] - 2027-01-01"
        for title in (
            "## 0.7.0 - Pending publication",
            "## [0.7.0] - Pending publication",
            "## 0.7",
        ):
            self.assertIsNone(pages.released_version(f"## [Unreleased]\n{title}\n{old}"))
        self.assertIsNone(pages.released_version("## [Unreleased]"))
        self.assertEqual(pages.released_version(f"## [Unreleased]\n{old}"), "0.6.0")

    def test_only_published_files_count(self):
        metadata = {
            "info": {"name": "pymecari", "version": "0.7.0"},
            "urls": [{"packagetype": k, "yanked": False} for k in ("sdist", "bdist_wheel")],
        }
        self.assertTrue(pages.published("0.7.0", metadata))
        self.assertFalse(pages.published("0.6.0", metadata))
        metadata["urls"][1]["yanked"] = True
        self.assertFalse(pages.published("0.7.0", metadata))

    def test_pending_skips_lookup_and_dated_release_emits_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "flags"
            with (
                patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}),
                patch.object(
                    Path, "read_text", return_value="## 0.7.0 - Pending publication"
                ) as read,
                patch("urllib.request.urlopen") as fetch,
            ):
                pages.main()
                fetch.assert_not_called()
                self.assertFalse(output.exists())
                read.return_value = "## [0.7.0] - 2027-01-02"
                fetch.return_value = io.BytesIO(
                    b'{"info":{"name":"pymecari","version":"0.7.0"},'
                    b'"urls":[{"packagetype":"sdist","yanked":false},'
                    b'{"packagetype":"bdist_wheel","yanked":false}]}'
                )
                pages.main()
                fetch.assert_called_once_with(
                    "https://pypi.org/pypi/pymecari/0.7.0/json", timeout=20
                )
            self.assertEqual(output.read_text(encoding="utf-8"), "publish=true\n")

    def test_both_publication_steps_require_approval(self):
        config = scope.workflow(Path(".github/workflows/docs.yml").read_bytes())
        build = config["jobs"]["build"]
        gate = next(step for step in build["steps"] if step.get("id") == "publication")
        self.assertEqual(
            gate["if"],
            "github.event_name != 'pull_request' && github.ref == 'refs/heads/main' "
            "&& vars.PYMECARI_PAGES == 'true'",
        )
        self.assertEqual(build["outputs"]["publish"], "${{ steps.publication.outputs.publish }}")
        upload = next(s for s in build["steps"] if "upload-pages-artifact" in s.get("uses", ""))
        self.assertEqual(upload["if"], "steps.publication.outputs.publish == 'true'")
        self.assertEqual(config["jobs"]["deploy"]["if"], "needs.build.outputs.publish == 'true'")
        self.assertIn("CHANGELOG.md", config["on"]["push"]["paths"])
