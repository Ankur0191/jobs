"""SGS-specific accordion expansion and progressive job-card scraping.

Selectors are based on the supplied SGS page source:
- accordion article: AccordionItemComponent_accordion-item
- accordion toggle: button AccordionItemComponent_accordion-item__button
- department: nested h3 AccordionItemComponent_accordion-item__headline
- expanded state: --is-active class on article and content
- content panel: AccordionItemComponent_accordion-item__content
- Show more: button[aria-label="Show more"] in AccordionContentResults
- job card: ResultItemSmartRecruiters_a-result-item-smart-recruiters
"""

from __future__ import annotations

import re
import time
from typing import Any, Callable
from urllib.parse import urlparse

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError


SITE_KEY = "sgs"
COMPANY_NAME = "SGS"

DEPARTMENTS = (
    "Inspection and Field Testing",
    "Laboratory & Testing",
    "Certification, Consulting, Training and Other Services",
    "Management, General Administration and Support Functions",
    "Sales, Customer Support",
    "Shared Services Center",
)

ARTICLE_SELECTOR = 'article[class*="AccordionItemComponent_accordion-item"]'
TOGGLE_SELECTOR = 'button[class*="AccordionItemComponent_accordion-item__button"]'
HEADLINE_SELECTOR = 'h3[class*="AccordionItemComponent_accordion-item__headline"]'
CONTENT_SELECTOR = 'div[class*="AccordionItemComponent_accordion-item__content"]'
SHOW_MORE_SELECTOR = (
    'button[aria-label="Show more"]'
    '[class*="AccordionContentResults_m-accordion-content-results__show-more"]'
)
JOB_CARD_SELECTOR = 'div[class*="ResultItemSmartRecruiters_a-result-item-smart-recruiters"]'


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def find_department_article(page: Any, department: str):
    """Return exact department article, toggle button, and content panel."""
    # Wait for Next.js hydration to render the accordion component before
    # searching. A fast DOMContentLoaded alone is not enough on this page.
    page.wait_for_selector(ARTICLE_SELECTOR, state="attached", timeout=30000)
    page.wait_for_function(
        """() => document.querySelectorAll(
          'article[class*="AccordionItemComponent_accordion-item"]'
        ).length >= 6""",
        timeout=30000,
    )
    articles = page.locator(ARTICLE_SELECTOR)
    matches = []

    for index in range(articles.count()):
        article = articles.nth(index)
        try:
            headline = article.locator(HEADLINE_SELECTOR).first
            if not headline.count():
                continue
            actual = _clean(headline.inner_text(timeout=2500))
            if actual.casefold() == department.casefold():
                toggle = article.locator(TOGGLE_SELECTOR).first
                content = article.locator(CONTENT_SELECTOR).first
                if toggle.count() and content.count():
                    matches.append((article, toggle, content))
        except Exception:
            continue

    if len(matches) != 1:
        discovered = []
        for index in range(articles.count()):
            try:
                h3 = articles.nth(index).locator(HEADLINE_SELECTOR).first
                if h3.count():
                    discovered.append(_clean(h3.inner_text(timeout=1000)))
            except Exception:
                pass
        raise LookupError(
            f"Expected exactly one SGS department article for '{department}', "
            f"found {len(matches)}. Departments visible in DOM: {discovered}"
        )

    return matches[0]


def _is_expanded(article: Any, content: Any) -> bool:
    try:
        article_class = article.get_attribute("class") or ""
        content_class = content.get_attribute("class") or ""
        article_active = "--is-active" in article_class
        content_active = "--is-active" in content_class
        if article_active and content_active and content.is_visible():
            return True
        if not article_active or not content_active:
            return False
        return content.is_visible()
    except Exception:
        return False


def _visible_show_more(content: Any):
    """Use the exact SGS button class, with aria-label fallback."""
    candidates = content.locator(SHOW_MORE_SELECTOR)
    for index in range(candidates.count()):
        candidate = candidates.nth(index)
        try:
            if candidate.is_visible() and candidate.is_enabled():
                return candidate
        except Exception:
            continue

    # Some deployments may alter the generated CSS suffix but retain aria-label.
    candidates = content.locator('button[aria-label="Show more"]')
    for index in range(candidates.count()):
        candidate = candidates.nth(index)
        try:
            if candidate.is_visible() and candidate.is_enabled():
                return candidate
        except Exception:
            continue
    return None


def _article_state(article: Any, content: Any) -> dict:
    """Read counts/classes in one browser round-trip."""
    return article.evaluate(
        """(article) => {
          const content = article.querySelector(
            '[class*="AccordionItemComponent_accordion-item__content"]'
          );
          const cards = content ? content.querySelectorAll(
            '[class*="ResultItemSmartRecruiters_a-result-item-smart-recruiters"]'
          ) : [];
          const buttons = content ? content.querySelectorAll(
            'button[aria-label="Show more"]'
          ) : [];
          return {
            articleActive: (article.className || '').includes('--is-active'),
            contentActive: !!content && (content.className || '').includes('--is-active'),
            contentVisible: !!content && getComputedStyle(content).display !== 'none',
            cardCount: cards.length,
            totalCardNodes: cards.length,
            showMoreCount: buttons.length
          };
        }"""
    )


def _wait_for_new_cards(article: Any, before_count: int, timeout_ms: int = 12000) -> dict:
    """Wait on DOM mutations instead of polling the whole accordion from Python."""
    return article.evaluate(
        """(article, args) => new Promise((resolve) => {
          const content = article.querySelector(
            '[class*="AccordionItemComponent_accordion-item__content"]'
          );
          if (!content) {
            resolve({cardCount: 0, totalCardNodes: 0, showMoreCount: 0});
            return;
          }
          let finished = false;
          let observer = null;
          let missingButtonTimer = null;
          const read = () => {
            const cards = content.querySelectorAll(
              '[class*="ResultItemSmartRecruiters_a-result-item-smart-recruiters"]'
            );
            const buttons = content.querySelectorAll('button[aria-label="Show more"]');
            return {
              cardCount: cards.length,
              totalCardNodes: cards.length,
              showMoreCount: buttons.length
            };
          };
          const finish = (result) => {
            if (finished) return;
            finished = true;
            if (observer) observer.disconnect();
            clearTimeout(timer);
            if (missingButtonTimer) clearTimeout(missingButtonTimer);
            resolve(result);
          };
          const check = () => {
            const state = read();
            if (state.cardCount > args.beforeCount) {
              finish(state);
              return;
            }
            // Some React loading states temporarily remove the button before
            // appending the next batch. Treat it as exhaustion only if it
            // remains absent for 1.5 seconds without any card growth.
            if (state.showMoreCount === 0 && !missingButtonTimer) {
              missingButtonTimer = setTimeout(() => {
                const latest = read();
                if (latest.cardCount <= args.beforeCount && latest.showMoreCount === 0) {
                  finish(latest);
                }
                missingButtonTimer = null;
              }, 1500);
            } else if (state.showMoreCount > 0 && missingButtonTimer) {
              clearTimeout(missingButtonTimer);
              missingButtonTimer = null;
            }
          };
          const timer = setTimeout(() => finish(read()), args.timeoutMs);
          observer = new MutationObserver(check);
          observer.observe(content, {childList: true, subtree: true, attributes: true});
          check();
        })""",
        {"beforeCount": before_count, "timeoutMs": timeout_ms},
    )


def _wait_for_expanded(page: Any, article: Any, content: Any, timeout_ms: int = 12000) -> bool:
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        page.wait_for_timeout(200)
        if _is_expanded(article, content):
            return True
    return False


def _click_accordion(page: Any, article: Any, toggle: Any, content: Any) -> None:
    """Click the actual header button and verify the exact active-class change."""
    toggle.scroll_into_view_if_needed(timeout=10000)
    try:
        toggle.click(timeout=7000)
    except PlaywrightTimeoutError:
        # Sticky chat widgets/overlays can intercept Playwright's hit-test.
        # HTMLElement.click still dispatches the normal DOM click event that
        # the site's React accordion handler listens for.
        toggle.evaluate("(el) => el.click()")

    if not _wait_for_expanded(page, article, content):
        state = _article_state(article, content)
        raise RuntimeError(
            "Clicked the SGS accordion header but it did not expand. "
            f"Observed state: {state}"
        )


def extract_department_jobs(
    article: Any,
    department: str,
    start_index: int = 0,
) -> list[dict]:
    """Extract only newly added cards using one browser-side DOM evaluation.

    start_index is the number of cards already loaded before the latest Show
    more click. This avoids rescanning and re-requesting every previous card.
    """
    return article.evaluate(
        """(article, args) => {
          const clean = (value) => (value || '').replace(/\\s+/g, ' ').trim();
          const content = article.querySelector(
            '[class*="AccordionItemComponent_accordion-item__content"]'
          );
          if (!content) return [];

          const cards = Array.from(content.querySelectorAll(
            '[class*="ResultItemSmartRecruiters_a-result-item-smart-recruiters"]'
          )).slice(args.startIndex);

          return cards.map((card) => {
            const titleNode = card.querySelector('h4');
            const link = card.querySelector('a[href*="jobs.smartrecruiters.com/SGS/"]');
            const categoryNode = card.querySelector('p');
            const locationNode = card.querySelector('dl[class*="__location"] dd');
            const metadataLists = Array.from(card.querySelectorAll('dl'));
            const employmentList = metadataLists.find((dl) =>
              !String(dl.className || '').toLowerCase().includes('location')
            );
            const employmentNode = employmentList
              ? employmentList.querySelector('dd')
              : null;
            const title = clean(titleNode ? titleNode.innerText : '');
            const url = link ? link.href : '';
            if (!title || !url) return null;

            const pathParts = new URL(url).pathname.split('/').filter(Boolean);
            return {
              title,
              url,
              job_id: pathParts[pathParts.length - 1] || null,
              category: clean(categoryNode ? categoryNode.innerText : '') || null,
              department: args.department,
              location: clean(locationNode ? locationNode.innerText : '') || null,
              employment_type: clean(employmentNode ? employmentNode.innerText : '') || null,
              card_text: clean(card.innerText || card.textContent).slice(0, 3500)
            };
          }).filter(Boolean);
        }""",
        {"department": department, "startIndex": max(0, int(start_index))},
    )


def _notify_progress(
    callback: Callable[[str, int, dict, Any, int], Any] | None,
    phase: str,
    click_number: int,
    state: dict,
    article: Any,
    start_index: int,
) -> None:
    if callback is not None:
        callback(phase, click_number, state, article, start_index)


def _click_show_more(page: Any, button: Any) -> None:
    """Click the supplied SGS Show more button, retrying via DOM click if needed."""
    # Locator.click performs Playwright's required auto-scroll itself.
    try:
        button.click(timeout=6000)
    except PlaywrightTimeoutError:
        button.evaluate("(el) => el.click()")


def expand_department_until_exhausted(
    page: Any,
    department: str,
    max_clicks: int = 300,
    on_progress: Callable[[str, int, dict, Any, int], Any] | None = None,
) -> dict:
    """Expand one department, scrape at every checkpoint, then stop at exhaustion."""
    started_at = time.monotonic()
    article, toggle, content = find_department_article(page, department)

    label = _clean(toggle.inner_text())
    match = re.search(r"\(([0-9,]+)\)\s*$", label)
    expected = int(match[1].replace(",", "")) if match else None
    opened_by_us = False
    if not _is_expanded(article, content):
        _click_accordion(page, article, toggle, content)
        opened_by_us = True

    initial_state = _article_state(article, content)
    if not initial_state["articleActive"] or not initial_state["contentActive"]:
        raise RuntimeError(
            f"Accordion '{department}' did not acquire the expected active classes: {initial_state}"
        )

    _notify_progress(on_progress, "accordion_opened", 0, initial_state, article, 0)

    clicked = 0
    no_growth_attempts = 0
    stop_reason = "show_more_disappeared"
    errors: list[str] = []

    while clicked < max_clicks:
        button = _visible_show_more(content)
        if button is None:
            stop_reason = "no_visible_enabled_show_more"
            break

        before = _article_state(article, content)
        try:
            _click_show_more(page, button)
            clicked += 1

            # MutationObserver waits until additional cards appear; no repeated
            # Python-to-browser polling is needed.
            after = _wait_for_new_cards(
                article,
                before["totalCardNodes"],
                timeout_ms=12000,
            )

            grew = after["totalCardNodes"] > before["totalCardNodes"]
            if grew:
                no_growth_attempts = 0
                _notify_progress(
                    on_progress,
                    "show_more_loaded",
                    clicked,
                    after,
                    article,
                    before["totalCardNodes"],
                )
            else:
                no_growth_attempts += 1
                errors.append(
                    f"Show more click {clicked} completed without a measurable increase "
                    f"in cards (before={before['cardCount']}, after={after['cardCount']})."
                )
                if no_growth_attempts >= 2:
                    stop_reason = "stopped_after_two_no_growth_attempts"
                    break

        except PlaywrightTimeoutError as exc:
            errors.append(f"Show more click timed out: {str(exc)[:240]}")
            stop_reason = "show_more_timeout"
            break
        except Exception as exc:
            errors.append(f"Show more click failed: {str(exc)[:240]}")
            stop_reason = "show_more_error"
            break

    if clicked >= max_clicks:
        stop_reason = "max_click_limit_reached"

    remaining_button = _visible_show_more(content)
    final_state = _article_state(article, content)
    if expected is None or final_state["cardCount"] != expected:
        errors.append(f"Department count mismatch: {final_state['cardCount']} of {expected}")
        stop_reason = "department_count_unverified"

    return {
        "department": department,
        "elapsed_seconds": round(time.monotonic() - started_at, 2),
        "accordion_clicked": opened_by_us,
        "accordion_verified_open": True,
        "show_more_clicks": clicked,
        "initial_job_cards": initial_state["cardCount"],
        "expected_job_cards": expected,
        "final_job_cards": final_state["cardCount"],
        "stop_reason": stop_reason,
        "remaining_visible_show_more": 1 if remaining_button is not None else 0,
        "errors": errors,
        "exhausted": stop_reason == "no_visible_enabled_show_more",
    }
