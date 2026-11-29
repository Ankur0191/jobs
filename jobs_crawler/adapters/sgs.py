"""SGS adapter metadata.

The initial crawler uses the shared Playwright engine. Keep SGS-specific
selectors and parsing rules here as they are discovered from real recordings.
"""

SITE_KEY = "sgs"
COMPANY_NAME = "SGS"

# Candidate terms used by later site-specific extraction improvements.
DEPARTMENT_TERMS = (
    "Certification",
    "Consulting",
    "Training",
    "Inspection",
    "Field Testing",
    "Laboratory",
    "Management",
    "Sales",
    "Customer Support",
    "Shared Services",
)
