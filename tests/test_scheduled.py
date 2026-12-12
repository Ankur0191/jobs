import unittest
from unittest.mock import Mock, patch
from jobs_crawler import scheduled as s
from tests.test_daily import company


class Scheduled(unittest.TestCase):
    def test_tracking(self):
        rows = [dict(status=k, is_tracked=True) for k in ("tracked","recently-added","active","paused")]
        rows.append(dict(status="tracked", is_tracked=False))
        with patch.object(s.daily, "pages", return_value=rows):
            self.assertEqual(list(s.tracked(Mock())), rows[:3])

    def test_resume_and_skip(self):
        client = Mock()
        co = company("sgs")
        cfg = s.daily.config_for(co)
        rows = [dict(title="Tester", job_id="1", job_url="https://example.org/job/1")]
        detail = Mock(side_effect=lambda r: r.update(description_raw="Test engineer " * 20))
        saved = {"career_jobs": [], "hiring_jobs": []}

        def read(query):
            if "offset=" in query and "offset=0" not in query:
                return []
            return saved[query.split("?")[0]]

        def write(method, path, batch, prefer):
            self.assertIn("ignore-duplicates", prefer)
            if path.startswith("hiring_jobs") and client.request.call_count == 2:
                raise RuntimeError("interrupted")
            saved[path.split("?")[0]].extend(batch)

        client.get.side_effect = read
        client.request.side_effect = write
        with patch.object(s.db, "_get_or_create_career_source", return_value={"id":"source"}):
            with self.assertRaises(RuntimeError):
                s.ingest(client, co, cfg, rows, detail, {})
            s.ingest(client, co, cfg, rows, detail, {})
            rows[0].update(job_url="https://example.org/job/1?utm_source=x", job_id="different")
            stats = {}
            s.ingest(client, co, cfg, rows, detail, stats)
        self.assertEqual(stats["skipped"], 1)
        self.assertEqual(detail.call_count, 1)
        self.assertEqual(client.request.call_count, 3)
        h, = saved["hiring_jobs"]
        c, = saved["career_jobs"]
        self.assertEqual(h["competitor_id"], co["id"])
        self.assertEqual(c["company_id"], co["id"])
        self.assertEqual(c["first_seen_at"], h["first_seen_at"])

    def test_empty_only_recovered_after_persistence(self):
        co = company("dekra")
        cfg = s.daily.config_for(co)
        client = Mock()
        for status in ("disabled", "paused", "empty"):
            client.get.return_value = [{"status":status,"id":"source"}]
            with self.assertRaises(RuntimeError):
                s.db._get_or_create_career_source(client, cfg, co, recover_empty=status != "empty")
        def get(query):
            if query.startswith("career_sources"):
                return [{"status":"empty","id":"source"}]
            if "career_source_id=eq." in query:
                return [{"id":"saved"}]
            return []
        client.get.side_effect = get
        rows = [dict(title="Tester", job_id="1", job_url="https://example.org/job/1")]
        def detail(row):
            row["description_raw"] = "Test engineer " * 20
        client.request.side_effect = [None, RuntimeError("write failed"), None, None]
        with self.assertRaises(RuntimeError):
            s.ingest(client, co, cfg, rows, detail, {})
        client.patch.assert_not_called()
        s.ingest(client, co, cfg, rows, detail, {})
        client.patch.assert_called_once()
        self.assertIn("status=eq.empty", client.patch.call_args.args[0])
        self.assertEqual(client.patch.call_args.args[1]["status"], "active")

    def test_rate_limit_delay(self):
        from jobs_crawler.adapters.routes import retry_interval
        self.assertEqual(retry_interval("130"), 130)
        self.assertEqual(retry_interval(None), 15)
        self.assertIsNone(retry_interval("unknown"))
        self.assertEqual(retry_interval("Sun, 06 Nov 1994 08:49:37 GMT"), 0)

    def test_large_backfill_and_rejection_counts(self):
        client = Mock()
        client.get.return_value = []
        co = company("tuv-sud")
        cfg = s.daily.config_for(co)
        rows = [dict(title="Tester", job_url=f"https://example.org/job/{i}") for i in range(220)]
        stats = {}
        with patch.object(s.db, "_get_or_create_career_source", return_value={"id":"source"}):
            s.ingest(client, co, cfg, rows, Mock(side_effect=ValueError("Short description")), stats)
        self.assertEqual(stats["detail_budget_seconds"], 600)
        self.assertEqual(stats["rejections"], {"Short description":5})
        self.assertEqual(stats["deferred"], 215)
        client.request.assert_not_called()

    def test_explicit_na_is_withheld(self):
        client = Mock()
        client.get.return_value = []
        co = company("tuv-rheinland")
        cfg = s.daily.config_for(co)
        rows = [dict(title="Tester", job_url="https://jobs.tuv.com/en/job/test/c3083")]
        stats = {}
        def detail(row):
            row["description_raw"] = "<p>NA</p>"
            raise ValueError("Insufficient job description")
        with patch.object(s.db, "_get_or_create_career_source", return_value={"id":"source"}):
            s.ingest(client, co, cfg, rows, detail, stats)
        self.assertEqual(stats["unavailable"], 1)
        self.assertEqual(stats["written"], 0)
        client.request.assert_not_called()

    def test_general_application_not_written(self):
        client = Mock()
        client.get.return_value = []
        co = company("mistrasgroup")
        cfg = s.daily.config_for(co)
        rows = [dict(title="Employment Application", job_url="https://example.org/job/1")]
        stats = {}
        with patch.object(s.db, "_get_or_create_career_source", return_value={"id":"source"}):
            s.ingest(client, co, cfg, rows, Mock(side_effect=ValueError("Generic employment application")), stats)
        self.assertEqual(stats["excluded"], 1)
        self.assertEqual(stats["failed"], 0)
        client.request.assert_not_called()
