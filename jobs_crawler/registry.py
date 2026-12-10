"""Competitor career sources and site-specific scraper configuration."""

from __future__ import annotations

SGS_URL = (
    "https://www.sgs.com/en/our-company/careers-at-sgs/job-opportunities"
    "?Contract%20Type=Casual%7CContract%7CFull-time%7CIntern%7CPart-time"
    "&Department=Certification%2C%20Consulting%2C%20Training%20and%20Other%20Services"
    "%7CInspection%20and%20Field%20Testing%7CLaboratory%20%26%20Testing"
    "%7CManagement%2C%20General%20Administration%20and%20Support%20Functions"
    "%7CSales%2C%20Customer%20Support%7CShared%20Services%20Center&page=1"
)

# Keep SGS_URL as the existing database source identity. The browser only needs
# the six department facets and must include new contract types automatically.
SGS_DISCOVERY_URL = SGS_URL.split("?")[0] + "?Department=" + SGS_URL.split("&Department=")[1]

BUREAU_VERITAS_URL = "https://jobs.bureauveritas.com/gb/en"
DEKRA_URL = (
    "https://careers.dekra.com/search/?searchby=distance&createNewAlert=false&q="
    "&geolocation=&d=10&lat=&lon=&optionsFacetsDD_country="
    "&optionsFacetsDD_facility=&optionsFacetsDD_customfield1="
    "&optionsFacetsDD_customfield5="
)
TUV_SUD_URL = (
    "https://jobs.tuvsud.com/search?facetFilters=%7B%22cust_brand%22%3A"
    "%5B%22T%C3%9CV+S%C3%9CD%22%5D%7D&locale=en_US&searchResultView=LIST"
    "&sortBy=date&pageNumber=0"
)
DNV_URL = (
    "https://jobs.dnv.com/job-search?business_unit%5B0%5D=Energy%20Systems"
    "&business_unit%5B1%5D=Business%20Assurance&business_unit%5B2%5D=Maritime"
    "&business_unit%5B3%5D=Global%20Shared%20Services&business_unit%5B4%5D=DNV%20Cyber"
    "&business_unit%5B5%5D=Industrial%20Services&business_unit%5B6%5D=Group"
    "&business_unit%5B7%5D=Life%20Sciences&business_unit%5B8%5D=Accelerator"
)

SITES = {
    "sgs": {
        "company": "SGS",
        "db_slug": "sgs",
        "start_url": SGS_URL,
        "adapter": "sgs",
        "portal": "smartrecruiters",
        "playbook_required": False,
        "notes": "SGS custom accordion adapter: open each department and exhaust Show more before moving on.",
    },
    "bureau_veritas": {
        "company": "Bureau Veritas",
        "db_slug": "bureau-veritas",
        "start_url": BUREAU_VERITAS_URL,
        "adapter": "bureau_veritas",
        "portal": "phenom",
        "playbook_required": False,
        "notes": "Record all 20 department filters, select/apply each required category, and demonstrate pagination.",
        "reference_categories": [
            {"name": "Audit / Certification", "count": 142},
            {"name": "Consultancy", "count": 80},
            {"name": "Customer Service", "count": 43},
            {"name": "Data Management", "count": 5},
            {"name": "Digital Transformation / Artificial Intelligence", "count": 9},
            {"name": "Engineering", "count": 525},
            {"name": "Finance & Accounting", "count": 21},
            {"name": "Human Resources", "count": 24},
            {"name": "Information Technology (IT)", "count": 7},
            {"name": "Inspection", "count": 422},
            {"name": "Internships, Apprenticeships and Graduate Traineeships", "count": 48},
            {"name": "Laboratory Services", "count": 141},
            {"name": "Legal and Compliance", "count": 7},
            {"name": "Marketing and Communications", "count": 5},
            {"name": "Procurement", "count": 3},
            {"name": "Project Management", "count": 76},
            {"name": "Quality, Health, Safety and Environment", "count": 80},
            {"name": "Sales", "count": 68},
            {"name": "Surveying", "count": 186},
            {"name": "Sustainability and Renewable Energy", "count": 19},
        ],
        "reference_count_total": 1911,
        "reference_count_note": "Counts supplied by the project owner on 2026-11-29; historical reference only, not a live count.",
    },
    "dekra": {
        "company": "DEKRA",
        "db_slug": "dekra",
        "start_url": DEKRA_URL,
        "adapter": "generic_recorder",
        "portal": "oracle_taleo_or_custom",
        "playbook_required": True,
        "notes": "Search portal uses result pagination and country/facility filters. Learn and validate before replay.",
    },
    "tuv_sud": {
        "company": "TÜV SÜD",
        "db_slug": "tuv-sud",
        "start_url": TUV_SUD_URL,
        "adapter": "generic_recorder",
        "portal": "custom_search",
        "playbook_required": True,
        "notes": "Brand-filtered search portal with pageNumber pagination. Learn and validate before replay.",
    },
    "dnv": {
        "company": "DNV",
        "db_slug": "dnv",
        "start_url": DNV_URL,
        "adapter": "generic_recorder",
        "portal": "custom_search",
        "playbook_required": True,
        "notes": "Business-unit filters with pagination. Learn and validate before replay.",
    },
    "tuv_rheinland": {
        "company": "TÜV Rheinland",
        "db_slug": "tuv-rheinland",
        "start_url": "https://tuv.com/in-en/careers",
        "adapter": "generic_recorder",
        "portal": "unverified",
        "playbook_required": True,
        "notes": "Fallback official careers URL from the existing TICRivalmap competitor registry; verify locale and result flow during learning.",
    },
    "intertek": {
        "company": "Intertek",
        "db_slug": "intertek",
        "start_url": "https://www.intertek.com/careers/",
        "adapter": "generic_recorder",
        "portal": "unverified",
        "playbook_required": True,
        "notes": "Fallback official careers URL from the existing TICRivalmap competitor registry; verify job search flow during learning.",
    },
    "applus": {
        "company": "Applus+",
        "db_slug": "applus",
        "start_url": "https://www.applus.com/global/en/careers",
        "adapter": "generic_recorder",
        "portal": "unverified",
        "playbook_required": True,
        "notes": "Fallback official careers URL from the existing TICRivalmap competitor registry; verify job search flow during learning.",
    },
    "kiwa": {
        "company": "Kiwa",
        "db_slug": "kiwa",
        "start_url": "https://careers.kiwa.com/en/careers/",
        "adapter": "generic_recorder",
        "portal": "unverified",
        "playbook_required": True,
        "notes": "Fallback official careers URL from the existing TICRivalmap competitor registry; verify job search flow during learning.",
    },
    "cotecna": {
        "company": "Cotecna",
        "db_slug": "cotecna",
        "start_url": "https://media.cotecna.com/en/about/careers/",
        "adapter": "generic_recorder",
        "portal": "unverified",
        "playbook_required": True,
        "notes": "Fallback official careers URL from the existing TICRivalmap competitor registry; verify job search flow during learning.",
    },
    "mistrasgroup": {
        "company": "MISTRAS Group",
        "db_slug": "mistrasgroup",
        "start_url": "https://www.mistrasgroup.com/company/careers/",
        "adapter": "generic_recorder",
        "portal": "unverified",
        "playbook_required": True,
        "notes": "Fallback official careers URL from the existing TICRivalmap competitor registry; verify job search flow during learning.",
    },
}

# The supplied Oracle HCM URL has no mapped competitor name in the brief, so
# it is retained as an unassigned lead rather than attached to the wrong brand.
UNMAPPED_SOURCES = {
    "oracle_hcm": {
        "start_url": "https://hcog.fa.em2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_2001/jobs",
        "company": None,
        "status": "needs_competitor_mapping",
        "notes": "Oracle-hosted career portal supplied without an identified TIC competitor.",
    }
}

ALIASES = {
    "bureau-veritas": "bureau_veritas",
    "bureau veritas": "bureau_veritas",
    "tuv-sud": "tuv_sud",
    "tüv süd": "tuv_sud",
    "tuv sud": "tuv_sud",
    "tuv-rheinland": "tuv_rheinland",
    "tüv rheinland": "tuv_rheinland",
    "mistras": "mistrasgroup",
}


def normalize_site_key(site_key: str) -> str:
    raw = " ".join(str(site_key).strip().lower().replace("_", " ").replace("-", " ").split())
    return ALIASES.get(raw, raw.replace(" ", "_"))


def get_site(site_key: str) -> dict:
    key = normalize_site_key(site_key)
    if key not in SITES:
        supported = ", ".join(sorted(SITES))
        raise ValueError(f"Unknown competitor '{site_key}'. Supported competitors: {supported}")
    return SITES[key]


def get_site_key(site_key: str) -> str:
    key = normalize_site_key(site_key)
    get_site(key)
    return key
