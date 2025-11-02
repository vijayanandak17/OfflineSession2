# app.py
"""
Flask + Playwright (sync) server with improved Google scraping and debug artifacts.
 - POST /search  -> Accept ticket JSON (must include "issue_description"), run a Google search,
                    return top 5 article titles + links and store the search in-memory.
 - GET  /search  -> List recent searches (optional ?limit=N).
 - GET  /search/<ticket_id> -> Get stored search result by ticket id.

Debugging:
 - If Google extraction fails, page HTML and screenshot are saved under ./debug/
 - If Google returns nothing, a fallback Bing scrape is attempted.

Environment variables:
 - HEADLESS (default "true")
 - MAX_WAIT_MS (default 15000)
 - EXTRA_WAIT_MS (default 3000)
 - DEBUG_SAVE (default "true") -> saves debug artifacts when no results found
"""

import os
import time
import urllib.parse
import pathlib
import json
from threading import Lock

from flask import Flask, request, jsonify
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
import requests
from bs4 import BeautifulSoup

app = Flask(__name__)

# storage
search_store = {}
store_lock = Lock()
_next_id = 1

DEBUG_DIR = pathlib.Path("./debug")
DEBUG_DIR.mkdir(parents=True, exist_ok=True)


def _get_next_id():
    global _next_id
    with store_lock:
        tid = _next_id
        _next_id += 1
    return tid


def _save_debug_artifacts(page, prefix: str):
    """Save page content & screenshot (if available) for debugging."""
    ts = int(time.time() * 1000)
    html_file = DEBUG_DIR / f"{prefix}_{ts}.html"
    png_file = DEBUG_DIR / f"{prefix}_{ts}.png"
    try:
        html = page.content()
        html_file.write_text(html, encoding="utf-8")
    except Exception:
        html_file = None
    try:
        page.screenshot(path=str(png_file), full_page=True)
    except Exception:
        png_file = None
    return (str(html_file) if html_file and html_file.exists() else None,
            str(png_file) if png_file and png_file.exists() else None)


def _bing_search_scratch(query: str, max_results: int = 5):
    """Simple fallback: scrape Bing HTML for top results using requests + BeautifulSoup.
       Not as robust as an official API but helpful as a fallback."""
    results = []
    try:
        q = urllib.parse.quote_plus(query)
        url = f"https://www.bing.com/search?q={q}"
        resp = requests.get(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
        }, timeout=10)
        if resp.status_code != 200:
            return results
        soup = BeautifulSoup(resp.text, "html.parser")
        items = soup.select("li.b_algo")
        for it in items:
            a = it.select_one("h2 a")
            if not a:
                continue
            title = a.get_text(strip=True)
            link = a.get("href")
            if title and link:
                results.append({"title": title, "link": link})
                if len(results) >= max_results:
                    break
    except Exception:
        return results
    return results


def google_search(query: str, max_results: int = 5,
                  timeout_ms: int = None, extra_wait_ms: int = None,
                  headless: bool = True, save_debug: bool = True):
    """
    Robust Google search via Playwright with several selector fallbacks and debug artifact saving.
    Returns (results_list, debug_info_dict)
    debug_info may contain 'html', 'screenshot', 'note'
    """
    if not query:
        return [], {"note": "empty query"}

    timeout_ms = int(timeout_ms or os.getenv("MAX_WAIT_MS", 15000))
    extra_wait_ms = int(extra_wait_ms or os.getenv("EXTRA_WAIT_MS", 3000))
    headless = str(headless).lower() in ("1", "true", "yes")
    save_debug = str(save_debug).lower() in ("1", "true", "yes")

    safe_q = urllib.parse.quote_plus(query)
    search_url = f"https://www.google.com/search?q={safe_q}&hl=en"

    results = []
    debug = {"source": "google", "note": None, "html": None, "screenshot": None}

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=headless, args=["--no-sandbox"])
            context = browser.new_context(user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ), viewport={"width": 1280, "height": 900})
            page = context.new_page()
            page.set_extra_http_headers({"Accept-Language": "en-US,en;q=0.9"})

            page.goto(search_url, timeout=timeout_ms)
            # small extra wait for JS
            page.wait_for_timeout(max(500, extra_wait_ms))

            # Attempt cookie/consent click (best-effort)
            try:
                # common consent selectors
                consent_selectors = [
                    'button:has-text("I agree")',
                    'button:has-text("I Agree")',
                    'button:has-text("Accept all")',
                    'button:has-text("Accept all cookies")',
                    'button#L2AGLb',
                    'form[action*="consent"] button'
                ]
                for s in consent_selectors:
                    try:
                        el = page.query_selector(s)
                        if el:
                            el.click(timeout=2000)
                            page.wait_for_timeout(500)
                            break
                    except Exception:
                        continue
            except Exception:
                pass

            # wait for results container if possible
            try:
                page.wait_for_selector("div#search", timeout=min(timeout_ms, 8000))
            except PlaywrightTimeoutError:
                # continue anyway
                pass

            # allow more time for dynamic content
            page.wait_for_timeout(extra_wait_ms)

            # Try multiple selector strategies in order.
            selectors_to_try = [
                "div#search a h3",            # common modern pattern
                "div.yuRUbf > a",            # older google block
                "a[href^='http'] h3",        # anchors with h3 child
                "h3",                        # generic h3 fallback
                "div.g a h3"                 # another common pattern
            ]

            elements = []
            for sel in selectors_to_try:
                try:
                    els = page.query_selector_all(sel)
                    if els:
                        elements = els
                        debug["note"] = f"matched selector: {sel}"
                        break
                except Exception:
                    continue

            # If still nothing, save debug artifacts and fall back to bing
            if not elements:
                debug["note"] = "no elements matched selectors"
                if save_debug:
                    html_path, png_path = _save_debug_artifacts(page, "google_debug")
                    debug["html"] = html_path
                    debug["screenshot"] = png_path
                # cleanup
                try:
                    context.close()
                except Exception:
                    pass
                try:
                    browser.close()
                except Exception:
                    pass
                return [], debug

            seen = set()
            for el in elements:
                try:
                    # If selector is an <a> element (e.g., "div.yuRUbf > a"), get title from anchor text or child h3
                    tag = el.evaluate("e => e.tagName.toLowerCase()")
                    if tag == "a":
                        title = el.inner_text().strip()
                        link = el.get_attribute("href")
                    else:
                        title = el.inner_text().strip()
                        link = el.evaluate("el => { const a = el.closest('a'); return a ? a.href : null; }")
                    if not title or not link:
                        continue
                    if link.startswith("/"):
                        # skip relative/internal google links
                        continue
                    if link in seen:
                        continue
                    seen.add(link)
                    results.append({"title": title, "link": link})
                    if len(results) >= max_results:
                        break
                except Exception:
                    continue

            # if results empty after elements parsed, optionally save debug artifacts
            if not results and save_debug:
                html_path, png_path = _save_debug_artifacts(page, "google_debug")
                debug["html"] = html_path
                debug["screenshot"] = png_path
                debug["note"] = debug.get("note") or "no results extracted from matched elements"

            try:
                context.close()
            except Exception:
                pass
            try:
                browser.close()
            except Exception:
                pass

    except Exception as e:
        debug["note"] = f"exception: {e}"
        return [], debug

    return results, debug


@app.route("/search", methods=["POST"])
def search_post():
    if not request.is_json:
        return jsonify({"error": "Request must be JSON"}), 400
    payload = request.get_json()
    issue_description = payload.get("issue_description") or payload.get("description") or ""
    if not issue_description:
        return jsonify({"error": "Missing field: issue_description"}), 400

    meta = {
        "user_name": payload.get("user_name"),
        "application_name": payload.get("application_name"),
        "priority": payload.get("priority"),
        "ticket_number": payload.get("ticket_number"),
        "date_time": payload.get("date_time"),
    }

    # run google search
    start = time.time()
    results, debug = [], {}
    try:
        results, debug = google_search(
            issue_description,
            max_results=5,
            timeout_ms=os.getenv("MAX_WAIT_MS"),
            extra_wait_ms=os.getenv("EXTRA_WAIT_MS"),
            headless=os.getenv("HEADLESS", "true"),
            save_debug=os.getenv("DEBUG_SAVE", "true"),
        )
    except Exception as e:
        # catch-playwright errors
        return jsonify({"error": "Search failed", "details": str(e)}), 500
    elapsed = time.time() - start

    # if google produced nothing, attempt Bing fallback
    fallback_used = False
    if not results:
        fallback_used = True
        try:
            results = _bing_search_scratch(issue_description, max_results=5)
            debug = debug or {}
            debug["fallback"] = "bing"
            debug["bing_count"] = len(results)
        except Exception:
            debug = debug or {}
            debug["fallback"] = "bing_failed"

    ticket_id = _get_next_id()
    item = {
        "ticket_id": ticket_id,
        "issue_description": issue_description,
        "meta": meta,
        "results": results,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "search_elapsed_seconds": elapsed,
        "debug": debug,
        "fallback_used": fallback_used,
    }
    with store_lock:
        search_store[ticket_id] = item

    response = {
        "ticket_id": ticket_id,
        "issue_description": issue_description,
        "num_results": len(results),
        "results": results,
        "debug": debug
    }
    return jsonify(response), 201


@app.route("/search", methods=["GET"])
def search_list():
    limit = int(request.args.get("limit", "10"))
    with store_lock:
        items = sorted(search_store.values(), key=lambda x: x["ticket_id"], reverse=True)[:limit]
    out = [
        {
            "ticket_id": i["ticket_id"],
            "issue_description": i["issue_description"],
            "num_results": len(i["results"]),
            "created_at": i["created_at"],
        }
        for i in items
    ]
    return jsonify(out)


@app.route("/search/<int:ticket_id>", methods=["GET"])
def search_get(ticket_id):
    with store_lock:
        item = search_store.get(ticket_id)
    if not item:
        return jsonify({"error": "ticket_id not found"}), 404
    return jsonify(item)


if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", 5000))
    debug_flag = str(os.getenv("DEBUG", "false")).lower() in ("1", "true", "yes")
    app.run(host=host, port=port, debug=debug_flag)
