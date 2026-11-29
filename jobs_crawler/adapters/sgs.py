"""SGS-specific department expansion.

The SGS recording shows each department as an expandable article containing a
repeated "Show more" control. Replay must not stop after the finite number of
Show more clicks captured in the human demonstration. Instead, expand each
department until the control disappears or two consecutive attempts produce
no additional DOM content.
"""

from __future__ import annotations

import re
import time
from typing import Any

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

SHOW_MORE_RE = re.compile(r"^\s*show\s+more\s*$", re.IGNORECASE)


def department_name_from_recorded_action(action: dict) -> str | None:
    """Match a recorded department toggle while ignoring its changing count."""
    target = action.get("target") or {}
    if action.get("kind") != "click":
        return None
    label = (target.get("name") or target.get("text") or "").strip()
    label = re.sub(r"\s*\(\s*[\d,]+\s*\)\s*$", "", label).strip()
    for department in DEPARTMENTS:
        if label.casefold() == department.casefold():
            return department
    return None


def _article_for_category(page: Any, department: str):
    # Counts in button labels change as vacancies change, so match the stable
    # department name while allowing an optional "(1,234)" suffix.
    pattern = re.compile(
        r"^" + re.escape(department) + r"\s*(?:\(\s*[\d,]+\s*\))?$",
        re.IGNORECASE,
    )
    button = page.get_by_role("button", name=pattern).first
    if not button.count():
        button = page.get_by_text(pattern).first
    if not button.count():
        raise LookupError(f"Could not find SGS department accordion: {department}")

    try:
        article = button.locator("xpath=ancestor::article[1]")
        if article.count():
            return button, article
    except Exception:
        pass
    return button, button.locator("xpath=..")


def _article_signature(article: Any) -> str:
    return article.evaluate(
        """el => {
          const text = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
          return JSON.stringify({
            textLength: text.length,
            childCount: el.querySelectorAll('*').length,
            scrollHeight: el.scrollHeight,
            tail: text.slice(-350)
          });
        }"""
    )


def _wait_for_article_growth(page: Any, article: Any, before: str, timeout_ms: int = 7000) -> bool:
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        page.wait_for_timeout(250)
        try:
            if _article_signature(article) != before:
                page.wait_for_timeout(350)
                return True
        except Exception:
            return True
    return False


def expand_department_until_exhausted(
    page: Any,
    department: str,
    max_clicks: int = 300,
) -> dict:
    """Open one SGS department and click Show more until no more content loads."""
    button, article = _article_for_category(page, department)

    expanded = (button.get_attribute("aria-expanded") or "").strip().lower()
    has_visible_more = False
    try:
        candidates = article.get_by_role("button", name=SHOW_MORE_RE)
        for index in range(min(candidates.count(), 5)):
            if candidates.nth(index).is_visible():
                has_visible_more = True
                break
    except Exception:
        pass

    if expanded == "false" or (expanded == "" and not has_visible_more):
        button.scroll_into_view_if_needed(timeout=10000)
        button.click(timeout=12000)
        page.wait_for_timeout(900)

    clicked = 0
    no_growth_attempts = 0
    stop_reason = "show_more_disappeared"
    errors: list[str] = []

    while clicked < max_clicks:
        try:
            show_more = article.get_by_role("button", name=SHOW_MORE_RE)
            visible_buttons = []
            for index in range(min(show_more.count(), 10)):
                candidate = show_more.nth(index)
                if candidate.is_visible() and candidate.is_enabled():
                    visible_buttons.append(candidate)
            if not visible_buttons:
                stop_reason = "no_visible_enabled_show_more"
                break

            # Re-query on every iteration: the portal changes its DOM after each
            # load, so the positional CSS selectors from the recording go stale.
            target = visible_buttons[-1]
            before = _article_signature(article)
            target.scroll_into_view_if_needed(timeout=10000)
            target.click(timeout=12000)
            clicked += 1

            grew = _wait_for_article_growth(page, article, before)
            if grew:
                no_growth_attempts = 0
            else:
                no_growth_attempts += 1
                errors.append(f"Show more click {clicked} did not change department content.")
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

    try:
        remaining = article.get_by_role("button", name=SHOW_MORE_RE)
        remaining_visible = sum(
            1 for index in range(min(remaining.count(), 10))
            if remaining.nth(index).is_visible()
        )
    except Exception:
        remaining_visible = -1

    return {
        "department": department,
        "show_more_clicks": clicked,
        "stop_reason": stop_reason,
        "remaining_visible_show_more": remaining_visible,
        "errors": errors,
        "exhausted": stop_reason == "no_visible_enabled_show_more",
    }
