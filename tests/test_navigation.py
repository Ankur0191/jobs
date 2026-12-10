import unittest
from urllib.parse import urlsplit, parse_qs
from jobs_crawler.adapters.sgs import DEPARTMENTS
from jobs_crawler.adapters.board import canonical
from jobs_crawler.registry import SGS_URL, SGS_DISCOVERY_URL
from jobs_crawler.daily import config_for


class Navigation(unittest.TestCase):
    def test_sgs_scope_and_source_identity(self):
        filters = parse_qs(urlsplit(SGS_DISCOVERY_URL).query)
        self.assertEqual(set(filters["Department"][0].split("|")), set(DEPARTMENTS))
        self.assertNotIn("Contract Type", filters)
        self.assertEqual(config_for(dict(slug="sgs", name="SGS"))["start_url"], SGS_URL)

    def test_workday_filter_is_not_a_job_id(self):
        url = "https://applus.wd3.myworkdayjobs.com/en-US/applus_careers/job/Bellaterra/Test_JR0000016977"
        self.assertEqual(canonical(url), canonical(url+"?locations=sample"))
        self.assertNotEqual(canonical(url), canonical(url+"?id=2"))
