"""Supported career portals and their starting URLs."""

SGS_URL = (
    "https://www.sgs.com/en/our-company/careers-at-sgs/job-opportunities"
    "?Contract%20Type=Casual%7CContract%7CFull-time%7CIntern%7CPart-time"
    "&Department=Certification%2C%20Consulting%2C%20Training%20and%20Other%20Services"
    "%7CInspection%20and%20Field%20Testing%7CLaboratory%20%26%20Testing"
    "%7CManagement%2C%20General%20Administration%20and%20Support%20Functions"
    "%7CSales%2C%20Customer%20Support%7CShared%20Services%20Center&page=1"
)

BUREAU_VERITAS_URL = "https://jobs.bureauveritas.com/gb/en/c/audit-certification-jobs"

SITES = {
    "sgs": {
        "company": "SGS",
        "start_url": SGS_URL,
        "adapter": "sgs",
        "notes": "Demonstrate the contract-type and department filters, expand any show-more controls, and show the job listing/detail flow.",
    },
    "bureau_veritas": {
        "company": "Bureau Veritas",
        "start_url": BUREAU_VERITAS_URL,
        "adapter": "bureau_veritas",
        "notes": "Demonstrate selecting all required department categories and applying/showing the results. The recording saves the sequence.",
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
}


def get_site(site_key: str) -> dict:
    key = site_key.strip().lower().replace("-", "_").replace(" ", "_")
    if key not in SITES:
        supported = ", ".join(sorted(SITES))
        raise ValueError(f"Unknown site '{site_key}'. Supported sites: {supported}")
    return SITES[key]
