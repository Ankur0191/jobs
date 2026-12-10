import os
import unittest
from unittest.mock import Mock, patch
from jobs_crawler import daily, staging
from tests.test_daily import Store, company


class Guards(unittest.TestCase):
    def test_project_mismatch(self):
        with patch.dict(os.environ, {"SUPABASE_URL": "https://wrong.supabase.co",
                                     "SUPABASE_SERVICE_ROLE_KEY": "fixture", "STAGING_PROJECT_REF": "a"*20}):
            with self.assertRaises(RuntimeError):
                staging.staging_client()

    def test_incomplete_discovery(self):
        def rows():
            for i in range(45):
                yield dict(job_url=f"https://example.org/{i}", title="Engineer")
            raise RuntimeError("truncated")
        client = Mock()
        with self.assertRaisesRegex(RuntimeError, "truncated"):
            daily.process(client, company("test"), {}, rows(), None, {})
        self.assertFalse(client.mock_calls)

    def test_bad_detail_blocks_all_batches(self):
        client = Store()
        co = company("test")
        rows = [dict(job_url=f"https://example.org/{i}", title="Engineer",
                     description_raw="JD" if i < 41 else "") for i in range(42)]
        with self.assertRaises(RuntimeError):
            daily.process(client, co, daily.config_for(co), rows, None,
                          dict(seen=0, skipped=0, written=0, failed=0))
        self.assertFalse(client.writes)

    def test_two_pass(self):
        pair = [company("sgs"), dict(company("bureau-veritas"), id="456")]
        records = {(c["id"], t, "job"): ("id", "date", "hash") for c in pair
                   for t in ["career_jobs", "hiring_jobs"]}
        stats = {c["slug"]: dict(seen=1, written=0, skipped=1, failed=0) for c in pair}
        with patch("builtins.print"), patch.object(staging, "active", return_value=pair), patch.object(
                staging, "snapshot", return_value=records), patch.object(
                    staging, "run_sources", return_value=stats) as run:
            staging.verify(Mock())
            self.assertEqual(run.call_count, 2)
            stats["sgs"]["written"] = 1
            with self.assertRaises(RuntimeError):
                staging.verify(Mock())
