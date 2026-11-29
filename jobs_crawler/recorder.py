"""Interactive headed-browser recorder.

The user navigates normally. Browser-side listeners emit compact interaction
metadata to Python; DOM snapshots and same-site XHR/fetch URLs are retained.
Passwords and common secret-like form values are deliberately excluded.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from playwright.sync_api import sync_playwright

from .extractor import extract_page
from .registry import get_site
from .storage import SiteStorage, append_jsonl, utc_now, write_json


RECORDER_INIT = r"""
(() => {
  if (window.__rivalMapRecorderInstalled) return;
  window.__rivalMapRecorderInstalled = true;

  const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();
  const cssPath = (el) => {
    if (!el || el.nodeType !== 1) return '';
    if (el.id) return '#' + CSS.escape(el.id);
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && node !== document.documentElement) {
      let part = node.tagName.toLowerCase();
      const testid = node.getAttribute('data-testid');
      if (testid) {
        part += '[data-testid="' + testid.replace(/"/g, '\\"') + '"]';
        parts.unshift(part);
        break;
      }
      if (node.parentElement) {
        const peers = Array.from(node.parentElement.children).filter(
          (peer) => peer.tagName === node.tagName
        );
        if (peers.length > 1) part += ':nth-of-type(' + (peers.indexOf(node) + 1) + ')';
      }
      parts.unshift(part);
      node = node.parentElement;
    }
    return parts.join(' > ');
  };
  const roleOf = (el) => {
    const role = el.getAttribute('role');
    if (role) return role;
    const tag = el.tagName.toLowerCase();
    if (tag === 'a') return 'link';
    if (tag === 'button') return 'button';
    if (tag === 'select') return 'combobox';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'input') {
      const type = (el.getAttribute('type') || 'text').toLowerCase();
      if (type === 'checkbox') return 'checkbox';
      if (type === 'radio') return 'radio';
      if (type === 'submit' || type === 'button') return 'button';
      return 'textbox';
    }
    return '';
  };
  const send = (payload) => {
    try {
      if (typeof window.__rivalmap_record_event === 'function') {
        window.__rivalmap_record_event(payload).catch(() => {});
      }
    } catch (_) {}
  };
  const info = (el) => {
    const tag = el && el.tagName ? el.tagName.toLowerCase() : '';
    const type = el && el.getAttribute ? (el.getAttribute('type') || '') : '';
    const inputName = el && el.getAttribute ? (el.getAttribute('name') || '') : '';
    const sensitive = /password|token|secret|authorization|api.?key|email|phone/i.test(
      type + ' ' + inputName
    );
    let value = '';
    if (el && el.value !== undefined && !sensitive && type.toLowerCase() !== 'password') {
      value = String(el.value).slice(0, 500);
    }
    return {
      tag,
      type,
      css: cssPath(el),
      role: roleOf(el),
      name: clean(
        (el && el.getAttribute && el.getAttribute('aria-label')) ||
        (el && (el.innerText || el.textContent)) || ''
      ).slice(0, 180),
      text: clean(el && (el.innerText || el.textContent)).slice(0, 180),
      href: el && el.href ? el.href : '',
      input_name: inputName,
      value,
      checked: !!(el && el.checked),
      sensitive_value_omitted: sensitive
    };
  };

  document.addEventListener('click', (event) => {
    const raw = event.target && event.target.closest
      ? event.target.closest('a,button,input,select,label,[role="button"],[role="checkbox"],[role="option"],[aria-expanded]')
      : null;
    if (!raw) return;
    const target = info(raw);
    if (!target.css && !target.text && !target.href) return;
    target.is_job_link = /\/job\/|\/jobs\/[a-z0-9_-]{5,}(?:[/?#]|$)|jobid=|requisition(?:id)?=/i.test(target.href);
    send({kind: 'click', at: new Date().toISOString(), target});
  }, true);

  document.addEventListener('change', (event) => {
    const el = event.target;
    if (!el || !/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName)) return;
    send({kind: 'change', at: new Date().toISOString(), target: info(el)});
  }, true);

  const scrollTimers = new WeakMap();
  const lastScrollPositions = new WeakMap();
  const documentScroller = document.scrollingElement || document.documentElement;
  if (documentScroller) {
    lastScrollPositions.set(documentScroller, {
      top: documentScroller.scrollTop || 0,
      left: documentScroller.scrollLeft || 0
    });
  }

  document.addEventListener('scroll', (event) => {
    const target = event.target === document
      ? (document.scrollingElement || document.documentElement)
      : event.target;
    if (!target || target.nodeType !== 1) return;

    const oldTimer = scrollTimers.get(target);
    if (oldTimer) clearTimeout(oldTimer);

    const timer = setTimeout(() => {
      const currentTop = target.scrollTop || 0;
      const currentLeft = target.scrollLeft || 0;
      const previous = lastScrollPositions.get(target) || {top: 0, left: 0};
      const deltaY = currentTop - previous.top;
      const deltaX = currentLeft - previous.left;

      send({
        kind: 'scroll',
        at: new Date().toISOString(),
        target: {
          css: target === documentScroller ? '' : cssPath(target),
          scroll_top: currentTop,
          scroll_left: currentLeft,
          delta_y: deltaY,
          delta_x: deltaX,
          direction_y: deltaY > 0 ? 'down' : (deltaY < 0 ? 'up' : 'none'),
          direction_x: deltaX > 0 ? 'right' : (deltaX < 0 ? 'left' : 'none'),
          is_document: target === documentScroller
        }
      });

      lastScrollPositions.set(target, {top: currentTop, left: currentLeft});
      scrollTimers.delete(target);
    }, 650);
    scrollTimers.set(target, timer);
  }, true);

  const originalPushState = history.pushState;
  history.pushState = function() {
    const result = originalPushState.apply(this, arguments);
    send({kind: 'spa_navigation', at: new Date().toISOString(), url: location.href});
    return result;
  };
  const originalReplaceState = history.replaceState;
  history.replaceState = function() {
    const result = originalReplaceState.apply(this, arguments);
    send({kind: 'spa_navigation', at: new Date().toISOString(), url: location.href});
    return result;
  };
  window.addEventListener('popstate', () => {
    send({kind: 'spa_navigation', at: new Date().toISOString(), url: location.href});
  });
})();
"""


class InteractiveRecorder:
    def __init__(self, site: str, start_url: str, slow_mo: int = 0):
        self.site = site
        self.config = get_site(site)
        self.company = self.config["company"]
        self.start_url = start_url
        self.slow_mo = max(0, int(slow_mo))
        self.storage = SiteStorage(site)
        self.actions: list[dict] = []
        self.visited_urls: list[str] = []
        self.network_requests: list[dict] = []
        self._network_seen: set[str] = set()
        self._pending_snapshot = True
        self._last_event_at = time.monotonic()
        self._last_snapshot_at = 0.0
        self._last_snapshot_url = ""
        self._snapshot_count = 0
        self._max_snapshots = 500
        self._page = None
        self._context = None

    @staticmethod
    def _sanitize_url(url: str) -> str:
        try:
            parsed = urlparse(url)
            safe_pairs = []
            for key, value in parse_qsl(parsed.query, keep_blank_values=True):
                if any(word in key.lower() for word in ("token", "secret", "auth", "session", "code", "key")):
                    value = "[REDACTED]"
                safe_pairs.append((key, value))
            return urlunparse(parsed._replace(query=urlencode(safe_pairs), fragment=""))
        except Exception:
            return url.split("#", 1)[0][:2000]

    def _record_event(self, source: Any, payload: dict) -> None:
        if not isinstance(payload, dict):
            return
        event = dict(payload)
        event["received_at"] = utc_now()
        target = event.get("target") or {}
        if target.get("sensitive_value_omitted"):
            target["value"] = ""
        if target.get("type", "").lower() == "password":
            target["value"] = ""
        event["target"] = target
        if event.get("url"):
            event["url"] = self._sanitize_url(event["url"])
        if target.get("href"):
            target["href"] = self._sanitize_url(target["href"])
        self.actions.append(event)
        append_jsonl(self.storage.recording_dir / "events.jsonl", event)
        self._last_event_at = time.monotonic()
        self._pending_snapshot = True

    def _on_navigation(self, frame: Any) -> None:
        try:
            if self._page is None or frame != self._page.main_frame:
                return
            url = self._sanitize_url(frame.url)
            if url and url != "about:blank" and (not self.visited_urls or self.visited_urls[-1] != url):
                self.visited_urls.append(url)
            self._pending_snapshot = True
            self._last_event_at = time.monotonic()
        except Exception:
            pass

    def _on_request(self, request: Any) -> None:
        try:
            if request.resource_type not in ("xhr", "fetch"):
                return
            url = self._sanitize_url(request.url)
            start_host = urlparse(self.start_url).netloc
            request_host = urlparse(url).netloc
            relevant = (
                request_host == start_host
                or any(word in url.lower() for word in ("job", "career", "search", "candidate", "requisition"))
            )
            if not relevant or url in self._network_seen:
                return
            self._network_seen.add(url)
            item = {
                "at": utc_now(),
                "method": request.method,
                "resource_type": request.resource_type,
                "url": url,
            }
            self.network_requests.append(item)
            append_jsonl(self.storage.recording_dir / "network.jsonl", item)
        except Exception:
            pass

    def _register_page(self, page: Any) -> None:
        self._page = page
        page.add_init_script(RECORDER_INIT)
        page.on("framenavigated", self._on_navigation)

    def _capture_snapshot(self) -> None:
        if self._page is None or self._snapshot_count >= self._max_snapshots:
            self._pending_snapshot = False
            return
        try:
            snapshot = extract_page(self._page)
            if not snapshot:
                return
            snapshot["site"] = self.site
            snapshot["company"] = self.company
            snapshot["recording_mode"] = "learning"
            snapshot["captured_at"] = utc_now()
            self.storage.save_snapshot(snapshot)
            self._snapshot_count += 1
            self._last_snapshot_at = time.monotonic()
            self._last_snapshot_url = snapshot.get("url", "")
            self._pending_snapshot = False
            print(
                f"[snapshot {self._snapshot_count}] "
                f"{len(snapshot.get('jobs') or [])} job links | "
                f"{len(snapshot.get('categories') or [])} category facets | "
                f"{snapshot.get('url', '')[:110]}"
            )
        except Exception as exc:
            print(f"[snapshot warning] {exc}")

    def run(self) -> Path:
        print()
        print(f"Learning mode: {self.company}")
        print(f"Starting URL: {self.start_url}")
        print("A headed Chromium window will open.")
        print("Navigate normally: click filters, expand controls, scroll, paginate, and inspect job pages.")
        print("When finished, return to this terminal and press Enter.")
        print()

        self.storage.recording_dir.mkdir(parents=True, exist_ok=True)
        for log_name in ("events.jsonl", "network.jsonl"):
            (self.storage.recording_dir / log_name).write_text("", encoding="utf-8")
        user_data_dir = Path.cwd() / "browser-data" / self.site
        user_data_dir.mkdir(parents=True, exist_ok=True)

        stop_event = threading.Event()

        def wait_for_enter() -> None:
            try:
                input("Press Enter here when your demonstration is complete... ")
            except EOFError:
                pass
            stop_event.set()

        input_thread = threading.Thread(target=wait_for_enter, daemon=True)
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(user_data_dir),
                headless=False,
                slow_mo=self.slow_mo,
                no_viewport=True,
                args=["--start-maximized"],
            )
            self._context = context
            context.expose_binding("__rivalmap_record_event", self._record_event)
            context.add_init_script(RECORDER_INIT)
            context.tracing.start(screenshots=True, snapshots=True, sources=True)
            context.on("request", self._on_request)
            context.on("page", self._register_page)

            page = context.pages[0] if context.pages else context.new_page()
            self._register_page(page)
            try:
                page.goto(self.start_url, wait_until="domcontentloaded", timeout=90000)
            except Exception as exc:
                print(f"[navigation warning] {exc}")
            self._pending_snapshot = True
            self._last_event_at = time.monotonic()
            input_thread.start()

            try:
                while not stop_event.is_set():
                    page.wait_for_timeout(200)
                    now = time.monotonic()
                    if self._pending_snapshot and now - self._last_event_at >= 1.0:
                        self._capture_snapshot()
                    elif (
                        self._page is not None
                        and self._page.url != self._last_snapshot_url
                        and now - self._last_event_at >= 1.0
                    ):
                        self._capture_snapshot()
            except KeyboardInterrupt:
                print("\n[interrupt] Finishing the recording.")
            finally:
                if self._page is not None:
                    self._capture_snapshot()
                playbook = {
                    "schema_version": 1,
                    "site": self.site,
                    "company": self.company,
                    "start_url": self.start_url,
                    "created_at": utc_now(),
                    "actions": self.actions,
                    "visited_urls": list(dict.fromkeys(self.visited_urls)),
                    "network_endpoints": self.network_requests,
                    "snapshot_count": self._snapshot_count,
                    "notes": self.config.get("notes", ""),
                }
                write_json(self.storage.playbook_path, playbook)
                trace_path = self.storage.recording_dir / "learning_trace.zip"
                try:
                    context.tracing.stop(path=str(trace_path))
                except Exception:
                    pass
                context.close()

        print()
        print(f"Saved playbook: {self.storage.playbook_path}")
        print(f"Recorded actions: {len(self.actions)}")
        print(f"Captured page states: {self._snapshot_count}")
        print(f"Network endpoints observed: {len(self.network_requests)}")
        print("Next: python -m jobs_crawler replay --site " + self.site + " --headed")
        return self.storage.playbook_path
