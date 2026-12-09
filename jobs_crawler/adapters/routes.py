"""Reviewed listing routes. Scopes differ, particularly corporate and regional boards."""
from ..registry import SITES

ROUTES = {
    "dekra": ("", "a.jobTitle-link", ".pagination a[title*='Next'], .pagination li.active + li a, a[rel=next]"),
    "tuv_sud": ("", "a.jobCardTitle", "button[aria-label='Go to next page']"),
    "dnv": ("", "a[href*='/job-search/']", "a.c-pagination__link[aria-label*='next' i],a.c-pagination__link:text-is('2')"),
    "tuv_rheinland": ("https://jobs.tuv.com/en", "a[href*='/job/'],a[href*='/jobs/'],a[href*='/offer/'],a[href*='/stellenangebot/']", "[aria-label='Next'],a[rel=next]"),
    "kiwa": ("", "a.link-list-item__link", "button:has-text('Load more')"),
    "cotecna": ("", "a.card-job-anchor", ""),
    "applus": ("https://applus.wd3.myworkdayjobs.com/applus_careers", "a[data-automation-id=jobTitle]", "button[aria-label='Next'],button[data-uxi-widget-type=nextButton]"),
    "intertek": ("https://hcog.fa.em2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_2001/jobs", "a[href*='/job/']", "button:has-text('Load More'),a[rel=next]"),
    "mistrasgroup": ("https://recruiting.ultipro.com/MIS1008/JobBoard/0e453acf-d578-055d-9df2-f788e73fadcf/", "a[href*='OpportunityDetail']", "button:has-text('Show more'),a:has-text('Load more'),button:has-text('Load more')"),
    "bureau_veritas": ("https://jobs.bureauveritas.com/gb/en/search-results", "a[href*='/job/']", "[aria-label*='next' i],a[rel=next]"),
    "sgs": ("https://careers.smartrecruiters.com/SGS", "a[href*='jobs.smartrecruiters.com/SGS/']", "button:has-text('Show more'),a:has-text('Show more')"),
}


def route(key):
    url, links, more = ROUTES[key]
    return url or SITES[key]["start_url"], links, more
