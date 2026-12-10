# Browser trace · 10 December 2026 IST

These counts describe one interactive Chrome session. They are observations for regression testing, never fixed production totals.

## SGS

The [global board](https://www.sgs.com/en/our-company/careers-at-sgs/job-opportunities) initially has no results. Full-time alone showed 2,970. Clear filters and leave contract type, location, business line, remote and keyword unrestricted. Open Department and select one value at a time. Wait for the corresponding article and checked value before continuing. Rapid selection lost three choices despite selection messages. The department-only URL in SGS_DISCOVERY_URL restored all six in a fresh tab. Keep the old source URL as the database identity.

| Department | Positions |
|---|---:|
| Inspection and Field Testing | 1,157 |
| Laboratory & Testing | 945 |
| Sales, Customer Support | 278 |
| Management, General Administration and Support Functions | 388 |
| Shared Services Center | 196 |
| Certification, Consulting, Training and Other Services | 418 |
| Total | 3,382 |

With Inspection alone the article grew from 10 to 20 links after activating Show more with Enter. Each department owns a separate control. The trace did not collect all 3,382 descriptions. The corporate board was previously inaccessible from the hosted runner.

## Bureau Veritas

[Search results](https://jobs.bureauveritas.com/gb/en/search-results) displayed 1,809 jobs across 20 category checkboxes. Legal and Compliance reduced the results to four while the URL initially stayed unchanged. Clear all filters restored 1,809. Wait for the results to settle. [Page 2](https://jobs.bureauveritas.com/gb/en/search-results?from=10&s=1) displayed ten links. [Page 181](https://jobs.bureauveritas.com/gb/en/search-results?from=1800&s=1) displayed nine and only a previous-page control. Calculate the terminal offset from the live count. Retain the requisition-based Phenom collector. This was a boundary check, not an exhaustive collection.

## Cotecna

[Careers](https://www.cotecna.com/en/about/careers) → Check our opportunities → All Locations. Selecting India produced five links and Indonesia two. Resetting to All Locations restored seven. The page directs users to LinkedIn for other opportunities. The seven cards cover only this board. Do not use the testimonial carousel as job pagination.

## Applus+

[Global careers](https://www.applus.com/global/en/careers) separates Corporate, Energy & Industry, Automotive, Laboratories and IDIADA. Three regional maps contain country markers. No validated complete country-to-board mapping yet.

- [Workday corporate](https://applus.wd3.myworkdayjobs.com/applus_careers) displayed three on page 1 of 1. Location → Bellaterra → View Jobs yielded two. Clear All restored three. Rubi showed one in the filter. The locations query parameter changed for the same JR identifier. GitHub previously received 429. Do not interpret a runner denial as an empty board.
- [IDIADA careers](https://www.applusidiada.com/global/en/careers) → Employment Opportunities → [SmartRecruiters](https://careers.smartrecruiters.com/ApplusIDIADA1). Repeated End navigation at the footer grew the visible list through 49, 73, 97, 121, 145, 169, 193 and 210 distinct links. A further scroll stayed at 210. The status counts loaded cards, so the adapter reports a sample until an independent total is available.
- North American iCIMS, corporate Workday and IDIADA have distinct scopes. Do not add their counts as a deduplicated group total. The separate IDIADA route is for diagnostics and does not automatically activate another competitor.

[GitHub Actions replay](https://github.com/Divyanshmandhotra/jobs/actions/runs/48442903915) reproduced 210 distinct IDIADA links in eight batches twice, with 210 unchanged fingerprints. One sample description yielded 3,692 characters. The two-pass check used in-memory comparisons and no production database.
