"""SGS-specific accordion expansion and progressive job-card scraping.

The page uses accordion buttons containing an h3 department name and a
separate count span. Each accordion contains a list of SmartRecruiters job
cards plus a repeated "Show more" button. This adapter targets that exact
structure, verifies that an accordion actually opened, and exposes a callback
after initial rendering and after every successful "Show more" load.
"""

from __future__ import annotations

import re
import time
from typing import Any, Callable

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

# Exact class family from the SGS HTML supplied by the user.
ACCORDION_BUTTON_SELECTOR = 'button[class*="accordion-item__button"]'
ACCORDION_HEADLINE_SELECTOR = 'h3[class*="accordion-item__headline"]'
SHOW_MORE_RE = re.compile(r"^\s*show\s+more\s*$", re.IGNORECASE)
JOB_CARD_SELECTOR = '[class*="ResultItemSmartRecruiters_a-result-item-smart-recruiters"]'


def _normalized(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _article_for_category(page: Any, department: str):
    """Find the accordion by its h3 text, not the combined accessible name."""
    buttons = page.locator(ACCORDION_BUTTON_SELECTOR)
    matches = []

    for index in range(buttons.count()):
        candidate = buttons.nth(index)
        try:
            headline = candidate.locator(ACCORDION_HEADLINE_SELECTOR).first
            if not headline.count():
                continue
            actual = _normalized(headline.inner_text(timeout=3000))
            if actual.casefold() == department.casefold():
                matches.append(candidate)
        except Exception:
            continue

    if len(matches) != 1:
        raise LookupError(
            f"Expected one SGS accordion for '{department}', found {len(matches)} "
            f"using selector {ACCORDION_BUTTON_SELECTOR!r}."
        )

    button = matches[0]
    article = button.locator("xpath=ancestor::article[1]")
    if not article.count():
        raise LookupError(
            f"Found the SGS accordion button for '{department}', "
            "but could not find its enclosing <article> container."
        )
    return button, article


def _is_expanded(button: Any, article: Any) -> bool:
    aria = (button.get_attribute("aria-expanded") or "").strip().lower()
    if aria == "true":
        return True
    if aria == "false":
        return False

    # The supplied SGS markup marks an open accordion with this SVG class.
    try:
        active_svg = button.locator('svg[class*="--is-active"]')
        if active_svg.count() and active_svg.first.is_visible():
            return True
    except Exception:
        pass

    # Fallback signal: Show more or job cards are visible inside this accordion.
    try:
        more = _visible_show_more_buttons(article)
        if more:
            return True
        cards = article.locator(JOB_CARD_SELECTOR)
        if any(cards.nth(i).is_visible() for i in range(min(cards.count(), 3))):
            return True
    except Exception:
        pass
    return False


def _visible_show_more_buttons(article: Any) -> list[Any]:
    buttons = article.locator("button")
    visible = []
    for index in range(buttons.count()):
        candidate = buttons.nth(index)
        try:
            if not candidate.is_visible() or not candidate.is_enabled():
                continue
            label = _normalized(candidate.inner_text(timeout=1500))
            if SHOW_MORE_RE.fullmatch(label):
                visible.append(candidate)
        except Exception:
            continue
    return visible


def _article_state(article: Any) -> dict:
    return article.evaluate(
        """(el) => {
          const clean = (value) => (value || '').replace(/\\s+/g, ' ').trim();
          const cards = Array.from(el.querySelectorAll(
            '[class*="ResultItemSmartRecruiters_a-result-item-smart-recruiters"]'
          ));
          const visibleCards = cards.filter((card) => {
            const rect = card.getBoundingClientRect();
            const style = window.getComputedStyle(card);
            return rect.width > 0 && rect.height > 0 &&
              style.display !== 'none' && style.visibility !== 'hidden';
          });
          const text = clean(el.innerText || el.textContent);
          const buttons = Array.from(el.querySelectorAll('button'))
            .filter((button) => clean(button.innerText || button.textContent).toLowerCase() === 'show more');
          return {
            textLength: text.length,
            cardCount: visibleCards.length,
            totalCardNodes: cards.length,
            showMoreCount: buttons.length,
            scrollHeight: el.scrollHeight,
            tail: text.slice(-300)
          };
        }"""
    )


def _wait_for_load(page: Any, article: Any, before: dict, timeout_ms: int = 15000) -> dict:
    """Wait for new cards/content, not merely a transient spinner mutation."""
    deadline = time.monotonic() + timeout_ms / 1000
    last_state = before
    while time.monotonic() < deadline:
        page.wait_for_timeout(300)
        try:
            state = _article_state(article)
            last_state = state
            if (
                state["cardCount"] > before["cardCount"]
                or state["totalCardNodes"] > before["totalCardNodes"]
                or state["textLength"] > before["textLength"] + 30
            ):
                page.wait_for_timeout(500)
                return _article_state(article)
            if state["showMoreCount"] == 0:
                return state
        except Exception:
            page.wait_for_timeout(300)
    return last_state


def _notify_progress(
    callback: Callable[[str, int, dict], Any] | None,
    phase: str,
    click_number: int,
    state: dict,
) -> None:
    if callback is not None:
        callback(phase, click_number, state)


def expand_department_until_exhausted(
    page: Any,
    department: str,
    max_clicks: int = 300,
    on_progress: Callable[[str, int, dict], Any] | None = None,
) -> dict:
    """Open an accordion, scrape after opening and each load, until exhausted."""
    button, article = _article_for_category(page, department)

    # Click the accordion explicitly unless the provided SVG/ARIA/DOM state says
    # it is already open. Do not infer "open" from recorded Show more clicks.
    opened_by_us = False
    if not _is_expanded(button, article):
        button.scroll_into_view_if_needed(timeout=10000)
        button.click(timeout=12000)
        opened_by_us = True

        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            page.wait_for_timeout(300)
            if _is_expanded(button, article):
                break
        if not _is_expanded(button, article):
            raise RuntimeError(
                f"Clicked the SGS accordion '{department}', but it did not enter an open state."
            )

    # Always capture the initially visible jobs before pressing Show more.
    initial_state = _article_state(article)
    _notify_progress(on_progress, "accordion_opened", 0, initial_state)

    clicked = 0
    no_growth_attempts = 0
    stop_reason = "show_more_disappeared"
    errors: list[str] = []
    scraped_states = [initial_state]

    while clicked < max_clicks:
        visible_buttons = _visible_show_more_buttons(article)
        if not visible_buttons:
            stop_reason = "no_visible_enabled_show_more"
            break

        target = visible_buttons[-1]
        before = _article_state(article)
        try:
            target.scroll_into_view_if_needed(timeout=10000)
            target.click(timeout=12000)
            clicked += 1

            after = _wait_for_load(page, article, before)
            grew = (
                after["cardCount"] > before["cardCount"]
                or after["totalCardNodes"] > before["totalCardNodes"]
                or after["textLength"] > before["textLength"] + 30
            )

            if grew:
                no_growth_attempts = 0
                scraped_states.append(after)
                # Save the newly revealed job cards before clicking Show more again.
                _notify_progress(on_progress, "show_more_loaded", clicked, after)
            else:
                no_growth_attempts += 1
                errors.append(
                    f"Show more click {clicked} did not reveal additional job cards/content."
                )
                if no_growth_attempts >= 2:
                    stop_reason = "stopped_after_two_no_growth_attempts"
                    break

        except PlaywrightTimeoutError as exc:
            errors.append(f"Show more timed out: {str(exc)[:220]}")
            stop_reason = "show_more_timeout"
            break
        except Exception as exc:
            errors.append(f"Show more failed: {str(exc)[:220]}")
            stop_reason = "show_more_error"
            break

    if clicked >= max_clicks:
        stop_reason = "max_click_limit_reached"

    remaining_visible = len(_visible_show_more_buttons(article))
    final_state = _article_state(article)

    return {
        "department": department,
        "accordion_clicked": opened_by_us,
        "accordion_verified_open": True,
        "show_more_clicks": clicked,
        "initial_job_cards": initial_state["cardCount"],
        "final_job_cards": final_state["cardCount"],
        "scrape_checkpoints": len(scraped_states),
        "stop_reason": stop_reason,
        "remaining_visible_show_more": remaining_visible,
        "errors": errors,
        "exhausted": stop_reason == "no_visible_enabled_show_more",
    }
