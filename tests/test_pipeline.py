import unittest
from unittest.mock import patch, Mock
from jobs_crawler import daily
from jobs_crawler.adapters import routes
from jobs_crawler.structured import structure
from tests.test_daily import Store, company


class Pipeline(unittest.TestCase):
    def test_source_isolation(self):
        co = company("applus")
        db = Mock()
        called = []

        def collect(client, competitor, stats, board):
            called.append((competitor["id"], board))
            if board == "applus":
                raise RuntimeError("429")
            stats["coverage"] = "scoped"

        with patch.object(daily, "crawl", collect), self.assertRaises(SystemExit):
            daily.run_sources(db, [co])
        self.assertEqual(called, [("123", "applus"), ("123", "applus_na"), ("123", "applus_idiada")])
        self.assertEqual([c.args[1]["status"] for c in db.patch.call_args_list], ["failed","scoped","scoped"])

    def test_scoped_board_must_be_stable(self):
        def observed(page, key, report):
            report.update(pages=[1], expected=None, complete=False, terminal="all_locations")
            return [{"job_url": next(page)}]
        with patch.object(routes, "discover", observed):
            stats = {}
            self.assertEqual(len(routes.verified_cards(iter(["x","x"]), "cotecna", stats)), 1)
            self.assertEqual(stats["coverage"], "scoped")
            with self.assertRaises(RuntimeError):
                routes.verified_cards(iter(["x","y"]), "cotecna")

    def test_technology_mentions(self):
        row = dict(title="R&amp;D",description_raw="<p>JavaScript and Python</p><p>Power BI, C++</p>")
        structure(row, {"key":"sample"})
        self.assertEqual(row["title"], "R&D")
        self.assertEqual(set(row["attributes"]["technology_mentions"]), {"JavaScript","Python","Power BI","C++"})

    def test_detail_failure_resumes_only_missing(self):
        co = company("other")
        db = Store()
        cfg = daily.config_for(co)
        rows = [dict(job_url=f"https://example.org/job/{n}", title="Engineer") for n in range(44)]
        calls = []
        def enrich(row):
            calls.append(row["job_url"])
            if len(calls) == 42:
                raise ValueError("invalid")
            row["description_raw"] = "Synthetic test job"
        def run():
            daily.process(db, co, cfg, rows, enrich, dict(seen=0, skipped=0, written=0, failed=0),
                          checkpoint_batches=True)
        with self.assertRaises(RuntimeError):
            run()
        self.assertEqual(len(db.writes), 43)
        run()
        self.assertEqual(len(db.writes), 44)
        self.assertEqual(calls[44:], ["https://example.org/job/41"])

    def test_global_pagination_rejects_duplicates(self):
        from jobs_crawler.adapters.dedicated import global_phenom
        page = Mock()
        a = {"jobId": "A", "title": "Engineer"}
        b = {"jobId": "B", "title": "Auditor"}
        for last, valid in ((a,False),(b,True)):
            payloads = [dict(totalHits=2, pageFrom="0", jobs=[a]),
                        dict(totalHits=2, pageFrom="1", jobs=[last])] * 2
            with patch("jobs_crawler.adapters.dedicated.bv._read_page_payload", side_effect=payloads):
                if valid:
                    self.assertEqual(len(global_phenom(page, {})), 2)
                else:
                    with self.assertRaisesRegex(RuntimeError,"unique count"):
                        global_phenom(page, {})

    def test_moving_total_discards_first_snapshot(self):
        from jobs_crawler.adapters.dedicated import global_phenom
        a = {"jobId": "A", "title": "Engineer"}
        b = {"jobId": "B", "title": "Auditor"}
        payloads = [dict(totalHits=2, pageFrom="0", jobs=[a]),
                    dict(totalHits=1, pageFrom="1", jobs=[b]),
                    dict(totalHits=1, pageFrom="0", jobs=[b])]
        stats = {}
        with patch("jobs_crawler.adapters.dedicated.bv._read_page_payload", side_effect=payloads):
            self.assertEqual([r["title"] for r in global_phenom(Mock(), stats)], ["Auditor"])
        self.assertIn("Total changed", stats["discarded"])

    def test_source_override(self):
        co = company("applus")
        co["crawl_options"] = {"url":"https://example.org/custom", "links":"a.job", "total":"#count"}
        self.assertEqual(daily.board_keys(co), ("applus",))
        self.assertFalse(daily.config_for(co)["reviewed_route"])
