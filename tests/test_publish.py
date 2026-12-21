"""Publish step: dated names, archive of older sets, pruning, path guard. Run from the repo root:

    python -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cx_publish as P  # noqa: E402

PARTS = ["", "-reference", "-companion", "-lookup", "-api-reference", "-cxql-reference", "-review", "-index", "-clusters"]
EXT = P.EXT


def touch(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class PublishTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.docs = os.path.join(self.root, "docs")
        self.api = os.path.join(self.root, "api")
        self.out = os.path.join(self.root, "output")

    def tearDown(self):
        self._tmp.cleanup()

    def build_docs(self, date, companion=True):
        for s in PARTS:
            if s == "-companion" and not companion:
                continue
            touch(os.path.join(self.docs, f"checkmarx-one-docs-{date}{s}{EXT[s]}"), date)
        touch(os.path.join(self.docs, f"changes-{date}.md"), date)

    def build_api(self, date):
        touch(os.path.join(self.api, "cxone_openapi.json"), "{}")
        touch(os.path.join(self.api, "API-SPEC-REPORT.md"), f"# Checkmarx One API spec - sync report ({date})\n")
        touch(os.path.join(self.api, "api-spec-drift.json"), "{}")
        touch(os.path.join(self.api, "api-spec-manifest.json"), "{}")

    def names(self, sub=""):
        d = os.path.join(self.out, sub)
        return sorted(n for n in os.listdir(d) if os.path.isfile(os.path.join(d, n)))

    def test_dated_names_and_bundle(self):
        self.build_docs("2026-12-15")
        self.build_api("2026-12-11")
        r = P.publish(self.docs, self.api, self.out)
        top = self.names()
        self.assertIn("cxone-user-docs-guide-2026-12-15.md", top)
        self.assertIn("cxone-user-docs-companion-2026-12-15.jsonl", top)
        self.assertIn("cxone-api-spec-2026-12-11.json", top)
        self.assertIn("cxone-api-spec-report-2026-12-11.md", top)
        self.assertIn("cxone-mirror-bundle-2026-12-15.zip", top)
        self.assertIn("README.md", top)
        self.assertEqual(r["spec_date"], "2026-12-11")
        with zipfile.ZipFile(os.path.join(self.out, "cxone-mirror-bundle-2026-12-15.zip")) as z:
            self.assertEqual(len(z.namelist()), 5)
        self.assertIn("cxone-user-docs-lookup-2026-12-15.md", self.names("supporting"))

    def test_older_set_is_archived_and_old_archives_trimmed(self):
        self.build_api("2026-12-11")
        for d in ("2026-09-01", "2026-10-01", "2026-11-01", "2026-12-01", "2026-12-15"):
            for n in os.listdir(self.docs) if os.path.isdir(self.docs) else []:
                os.remove(os.path.join(self.docs, n))
            self.build_docs(d)
            P.publish(self.docs, self.api, self.out)
        top = self.names()
        self.assertNotIn("cxone-user-docs-guide-2026-12-01.md", top)
        self.assertIn("cxone-user-docs-guide-2026-12-15.md", top)
        dates = sorted(os.listdir(os.path.join(self.out, "archive")))
        self.assertEqual(len(dates), P.ARCHIVE_KEEP)
        self.assertEqual(dates[-1], "2026-12-01")

    def test_undated_files_in_output_are_left_alone(self):
        self.build_docs("2026-12-15")
        self.build_api("2026-12-11")
        touch(os.path.join(self.out, "cxone-api-spec-overview.md"))
        P.publish(self.docs, self.api, self.out)
        self.assertIn("cxone-api-spec-overview.md", self.names())

    def test_prune_waits_for_companion(self):
        self.build_docs("2026-11-01")
        self.build_docs("2026-12-15", companion=False)
        self.assertEqual(P.prune_working(self.docs), [])
        touch(os.path.join(self.docs, "checkmarx-one-docs-2026-12-15-companion.jsonl"))
        removed = P.prune_working(self.docs)
        self.assertTrue(removed)
        self.assertTrue(all("2026-11-01" in n for n in removed))
        self.assertTrue(os.path.isfile(os.path.join(self.docs, "checkmarx-one-docs-2026-12-15.md")))

    def test_path_guard(self):
        with self.assertRaises(ValueError):
            P._safe(self.out, "..", "elsewhere.txt")
        self.assertTrue(P._safe(self.out, "supporting", "a.md").startswith(os.path.abspath(self.out)))

    def test_nothing_to_publish(self):
        os.makedirs(self.docs)
        os.makedirs(self.api)
        self.assertEqual(P.publish(self.docs, self.api, self.out)["published"], 0)


if __name__ == "__main__":
    unittest.main()
