import unittest
from unittest.mock import Mock
from jobs_crawler import daily
from jobs_crawler.adapters.board import canonical, postings
from jobs_crawler.registry import SITES


class Store:
    def __init__(self):
        self.state = {}
        self.writes = []

    def get(self, query):
        if "offset=0" not in query and not query.startswith("career_sources"):
            return []
        if query.startswith("career_sources"):
            return [{"id": "source"}]
        return list(self.state.values())

    def patch(self, *args):
        pass

    def request(self, method, path, payload):
        assert path == "rpc/commit_job_batch"
        for item in payload["batch"]:
            self.writes.append(item)
            key = item["h"]["external_job_id"]
            self.state[key] = dict(external_job_id=key, fingerprint=item["fingerprint"])


def company(key):
    return dict(id="123", slug=key, name=key, organization_id="org", domain="example.org",
                is_active=True, careers_url="https://example.org/jobs")


class Daily(unittest.TestCase):
    def test_registry_and_incremental(self):
        for key in SITES:
            with self.subTest(key=key):
                co = company(key)
                co.pop("careers_url")
                cfg = daily.config_for(co)
                store = Store()
                row = dict(title="Engineer", job_url="https://example.org/job/1", job_id="1")
                detail = Mock(side_effect=lambda r: r.update(description_raw="Job responsibilities"))
                def run():
                    stats = dict(seen=0, skipped=0, written=0, failed=0)
                    daily.process(store, co, cfg, [row, row], detail, stats)
                    return stats
                self.assertEqual(run()["written"], 1)
                row.update(job_url=row["job_url"] + "?utm_source=test", title=" Engineer  ")
                self.assertEqual(run()["skipped"], 1)
                row.update(location="Delhi")
                self.assertEqual(run()["written"], 1)
                self.assertEqual(detail.call_count, 2)
                self.assertEqual(store.writes[0]["h"]["id"], store.writes[1]["h"]["id"])
                self.assertEqual(store.writes[1]["c"]["location"], "Delhi")

    def test_legacy_seed(self):
        client = Mock()
        old = dict(external_job_id="7", title="Developer", canonical_url="https://example.org/job/7")
        client.get.return_value = [old]
        candidate = daily.prepare(dict(job_id="7", title="Developer", job_url=old["canonical_url"]))
        seed = daily.bootstrap(client, "cid", {"id": "s"}, {"7": candidate})
        self.assertEqual(seed, {"7": candidate[1]})
        client.upsert_batch.assert_called_once()
        old["title"] = "Different"
        self.assertEqual(daily.bootstrap(client, "cid", {"id": "s"}, {"7": candidate}), {})

    def test_dynamic(self):
        client = Mock()
        client.get.side_effect = [[company("new-co")], [dict(company("off"), is_active=False), dict(company("untracked"), is_tracked=False), dict(company("inactive"), status="inactive")], []]
        configs = [daily.config_for(c) for c in daily.active(client)]
        self.assertEqual([c["key"] for c in configs], ["new_co"])
        self.assertEqual(configs[0]["adapter"], "board")

    def test_failure(self):
        store = Store()
        co = company("new")
        cfg = daily.config_for(co)
        row = dict(job_url="https://example.org/jobs/2", title="Engineer", description_raw="JD")
        def run():
            daily.process(store, co, cfg, [row], None, dict(seen=0, skipped=0, written=0, failed=0))
        original = store.request
        store.request = Mock(side_effect=RuntimeError("transaction aborted"))
        with self.assertRaises(RuntimeError):
            run()
        self.assertFalse(store.state)
        store.request = original
        run()
        self.assertEqual(len(store.writes), 1)
        row["title"] = " "
        with self.assertRaises(RuntimeError):
            run()
        self.assertEqual(len(store.writes), 1)

    def test_graph(self):
        job = {"@type": "JobPosting", "title": "Developer"}
        self.assertEqual(list(postings({"@graph": [job, {"@type": "WebSite"}]})), [job])
        self.assertNotEqual(canonical("https://x.org/jobs?id=1"), canonical("https://x.org/jobs?id=2"))
        with self.assertRaises(ValueError):
            canonical("file:///tmp/a")
