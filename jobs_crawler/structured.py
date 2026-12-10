"""Consistent projection of source fields without inventing missing attributes."""
import re
from html import unescape
from html.parser import HTMLParser

TECHNOLOGIES = ("Python", "SQL", "JavaScript", "TypeScript", "Java", "C++", "C#",
                "AWS", "Azure", "Kubernetes", "Docker", "SAP", "Power BI", "Tableau",
                "React", "PostgreSQL", "AutoCAD", "Salesforce", "TensorFlow", "PyTorch")


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def structure(row, cfg):
    parser = Text()
    parser.feed(str(row.get("description_raw") or ""))
    parser.close()
    plain = " ".join(" ".join(parser.parts).split())
    if not plain or not str(row.get("title") or "").strip():
        raise ValueError("Missing title or description")
    row["title"] = " ".join(unescape(str(row["title"])).split())
    row["description_raw"] = plain
    terms = [term for term in TECHNOLOGIES if re.search(
        r"(?<![\w+#])" + re.escape(term) + r"(?![\w+#])", plain, re.I)]
    row["attributes"] = {**(row.get("attributes") or {}), "board": cfg["key"],
                         "scope": cfg.get("scope", "configured_board"),
                         "discovery_url": cfg.get("discovery_url", cfg.get("start_url")),
                         "technology_mentions": terms}
