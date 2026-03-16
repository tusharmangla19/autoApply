"""
Universal External Job Application Module.

Architecture:
  1. Open external URL
  2. Dismiss popups / cookie banners
  3. Detect login-walls → skip if login required
  4. Check for iframes → switch if needed
  5. Extract FULL page content (text + all interactive elements)
  6. Send resume + user info + full page to Gemini in ONE call
  7. Gemini decides: click Apply button, fill form, navigate, etc.
  8. Execute Gemini's actions
  9. Loop (for multi-step flows: job page → apply form → submit)
  10. Detect success / failure

This is a UNIVERSAL approach — no per-ATS parsers.
Gemini gets full autonomy to decide how to apply.
"""

from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    TimeoutException, NoSuchElementException,
    ElementClickInterceptedException, StaleElementReferenceException,
    NoSuchFrameException
)
import time
import json
import os
import re

from config.settings import apply_to_external_links
from config.questions import (
    default_resume_path, user_information_all
)
from modules.helpers import print_lg


# ---------------------------------------------------------------------------
#  Shared Utilities
# ---------------------------------------------------------------------------

def _dismiss_popups(driver):
    """Try to close cookie banners, GDPR popups, chat widgets, etc."""
    dismiss_patterns = [
        "//button[contains(translate(text(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'accept')]",
        "//button[contains(translate(text(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'agree')]",
        "//button[contains(translate(text(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'got it')]",
        "//button[contains(translate(text(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'i understand')]",
        "//button[contains(translate(text(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'close')]",
        "//button[@aria-label='Close']",
        "//button[@aria-label='Dismiss']",
        "//div[contains(@class,'cookie')]//button",
        "//div[contains(@class,'consent')]//button",
    ]
    for xpath in dismiss_patterns:
        try:
            btns = driver.find_elements(By.XPATH, xpath)
            for btn in btns:
                if btn.is_displayed():
                    driver.execute_script("arguments[0].click();", btn)
                    time.sleep(0.3)
        except Exception:
            pass


def _detect_login_wall(driver):
    """
    Check if the page requires login/account creation.
    Returns (True, reason) if login required, else (False, None).
    """
    try:
        page_text = driver.find_element(By.TAG_NAME, "body").text.lower()
        url = driver.current_url.lower()

        login_url_patterns = ["login", "signin", "sign-in", "sign_in", "auth", "sso", "account/create"]
        for pat in login_url_patterns:
            if pat in url:
                return True, f"URL contains '{pat}'"

        has_login_keyword = any(kw in page_text for kw in [
            "sign in", "log in", "login", "create account",
            "create an account", "register to apply", "sign up to apply",
        ])
        has_password_field = bool(driver.find_elements(By.CSS_SELECTOR, "input[type='password']"))

        if has_login_keyword and has_password_field:
            app_fields = driver.find_elements(By.CSS_SELECTOR,
                "input[name*='first'], input[name*='last'], input[name*='phone'], "
                "input[name*='resume'], input[type='file'], textarea"
            )
            if len(app_fields) < 2:
                return True, "Login/account creation required"

    except Exception as e:
        print_lg(f"Login wall detection error: {e}")

    return False, None


def _switch_to_form_iframe(driver):
    """Detect and switch into iframe containing the application form."""
    try:
        iframes = driver.find_elements(By.TAG_NAME, "iframe")
        for iframe in iframes:
            try:
                src = (iframe.get_attribute("src") or "").lower()
                title = (iframe.get_attribute("title") or "").lower()
                _id = (iframe.get_attribute("id") or "").lower()
                keywords = ["apply", "application", "greenhouse", "lever",
                            "workday", "icims", "careers", "job", "form"]
                if any(kw in src or kw in title or kw in _id for kw in keywords):
                    driver.switch_to.frame(iframe)
                    print_lg(f"Switched to iframe: src={src[:80]}")
                    return True
            except (StaleElementReferenceException, NoSuchFrameException):
                pass
    except Exception as e:
        print_lg(f"iframe detection error: {e}")
    return False


def _upload_resume(driver):
    """Attempt to find file input and upload resume."""
    try:
        resume_abs_path = os.path.abspath(default_resume_path)
        if not os.path.exists(resume_abs_path):
            print_lg(f"Resume not found at {resume_abs_path}")
            return False

        file_inputs = driver.execute_script(
            "return Array.from(document.querySelectorAll('input[type=\"file\"]'));"
        )
        for f_in in file_inputs:
            try:
                driver.execute_script("""
                    var el = arguments[0];
                    el.style.display = 'block';
                    el.style.visibility = 'visible';
                    el.style.opacity = '1';
                    el.style.height = 'auto';
                    el.style.width = 'auto';
                    el.style.position = 'relative';
                """, f_in)
                f_in.send_keys(resume_abs_path)
                print_lg("Successfully uploaded resume!")
                time.sleep(1)
                return True
            except Exception:
                pass

        # Try inside iframes
        iframes = driver.find_elements(By.TAG_NAME, "iframe")
        for iframe in iframes:
            try:
                driver.switch_to.frame(iframe)
                inner_inputs = driver.execute_script(
                    "return Array.from(document.querySelectorAll('input[type=\"file\"]'));"
                )
                for f_in in inner_inputs:
                    try:
                        driver.execute_script("""
                            var el = arguments[0];
                            el.style.display = 'block'; el.style.visibility = 'visible';
                        """, f_in)
                        f_in.send_keys(resume_abs_path)
                        print_lg("Uploaded resume inside iframe!")
                        driver.switch_to.default_content()
                        return True
                    except Exception:
                        pass
                driver.switch_to.default_content()
            except Exception:
                try:
                    driver.switch_to.default_content()
                except Exception:
                    pass

        print_lg("No file input found for resume upload.")
        return False
    except Exception as e:
        print_lg(f"Resume upload error: {e}")
        return False


def _detect_success(driver, url_before_submit):
    """After clicking submit, check if application was successful."""
    success_patterns = [
        "thank you for applying", "thanks for applying",
        "application received", "application submitted",
        "successfully submitted", "we've received your application",
        "application has been submitted", "you have applied",
        "application complete", "we got your application",
    ]
    error_patterns = [
        "required field", "please fill", "is required", "invalid",
        "please correct", "missing information", "this field is required",
    ]

    try:
        time.sleep(3)
        current_url = driver.current_url
        page_text = driver.find_element(By.TAG_NAME, "body").text.lower()

        for pattern in error_patterns:
            if pattern in page_text:
                return False, f"Form error: '{pattern}'"

        url_changed = current_url != url_before_submit

        for pattern in success_patterns:
            if pattern in page_text:
                return True, f"Success: '{pattern}'"

        if url_changed and not any(kw in current_url.lower() for kw in ["error", "login", "register", "signup", "step", "auth"]):
            return True, f"URL changed to: {current_url[:80]}"

    except Exception:
        pass

    return None, "Could not determine status"


def _extract_json_from_text(text):
    """Extract JSON array from LLM response text."""
    if not isinstance(text, str):
        return text

    text = text.replace('```json', '').replace('```', '').strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    match = re.search(r'\[[\s\S]*\]', text)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass

    match = re.search(r'\{[\s\S]*\}', text)
    if match:
        try:
            result = json.loads(match.group())
            return [result] if isinstance(result, dict) else result
        except json.JSONDecodeError:
            pass

    raise json.JSONDecodeError("Could not extract valid JSON", text, 0)


# ---------------------------------------------------------------------------
#  FULL PAGE DOM Extraction — captures ALL interactive elements + page text
# ---------------------------------------------------------------------------

EXTRACT_DOM_SCRIPT = """
let elements = [];
let idx = 0;

function isVisible(el) {
    if (!el.offsetParent && el.type !== 'radio' && el.type !== 'checkbox' && el.type !== 'hidden') return false;
    let style = window.getComputedStyle(el);
    return style.display !== 'none' && style.visibility !== 'hidden' && style.opacity !== '0';
}

function isInsideExcludedArea(el) {
    let node = el;
    while (node && node !== document.body) {
        let cls = (node.className && typeof node.className === 'string') ? node.className.toLowerCase() : '';
        let id = (node.id || '').toLowerCase();
        if (cls.includes('cookie') || cls.includes('consent') || cls.includes('chat-widget') ||
            id.includes('cookie') || id.includes('consent') || id.includes('chat')) return true;
        node = node.parentElement;
    }
    return false;
}

function getLabel(el) {
    let labelText = '';
    if (el.id) {
        let lbl = document.querySelector('label[for="' + el.id + '"]');
        if (lbl) labelText = lbl.innerText;
    }
    if (!labelText) { let p = el.closest('label'); if (p) labelText = p.innerText; }
    if (!labelText && el.getAttribute('aria-label')) labelText = el.getAttribute('aria-label');
    if (!labelText && el.getAttribute('aria-labelledby')) {
        labelText = el.getAttribute('aria-labelledby').split(' ').map(id => {
            let n = document.getElementById(id); return n ? n.innerText : '';
        }).join(' ');
    }
    if (!labelText && el.placeholder) labelText = el.placeholder;
    if (!labelText) {
        let prev = el.previousElementSibling;
        if (prev && ['LABEL','SPAN','DIV','P'].includes(prev.tagName)) labelText = prev.innerText;
    }
    if (!labelText) {
        let parent = el.closest('div');
        if (parent) {
            let lbl = parent.querySelector('label, span.label, .field-label, .form-label, legend');
            if (lbl) labelText = lbl.innerText;
        }
    }
    return (labelText || '').trim().substring(0, 200);
}

function buildSelector(el, index) {
    if (el.id) return '#' + CSS.escape(el.id);
    if (el.name) return el.tagName.toLowerCase() + '[name="' + el.name + '"]';
    for (let attr of el.attributes) {
        if (attr.name.startsWith('data-') && attr.value) {
            let sel = el.tagName.toLowerCase() + '[' + attr.name + '="' + attr.value + '"]';
            if (document.querySelectorAll(sel).length === 1) return sel;
        }
    }
    // stamp data attribute as fallback
    el.setAttribute('data-ext-idx', index.toString());
    return el.tagName.toLowerCase() + '[data-ext-idx="' + index + '"]';
}

// --- Collect ALL interactive elements on the page ---

// 1. Input fields (text, email, tel, number, radio, checkbox, etc.)
document.querySelectorAll('input:not([type="hidden"]):not([type="file"])').forEach(el => {
    if (!isVisible(el) && el.type !== 'radio' && el.type !== 'checkbox') return;
    if (isInsideExcludedArea(el)) return;
    elements.push({
        selector: buildSelector(el, idx),
        tag: 'input', type: el.type || 'text',
        label: getLabel(el), placeholder: el.placeholder || '',
        value: el.value || '',
        required: el.required || el.getAttribute('aria-required') === 'true',
        index: idx++
    });
});

// 2. Textareas
document.querySelectorAll('textarea').forEach(el => {
    if (!isVisible(el) || isInsideExcludedArea(el)) return;
    elements.push({
        selector: buildSelector(el, idx),
        tag: 'textarea', type: 'textarea',
        label: getLabel(el), placeholder: el.placeholder || '',
        value: el.value || '',
        required: el.required || el.getAttribute('aria-required') === 'true',
        index: idx++
    });
});

// 3. Selects (dropdowns)
document.querySelectorAll('select').forEach(el => {
    if (!isVisible(el) || isInsideExcludedArea(el)) return;
    elements.push({
        selector: buildSelector(el, idx),
        tag: 'select', type: 'select',
        label: getLabel(el),
        options: Array.from(el.options).map(o => ({value: o.value, text: o.text})),
        value: el.value || '',
        required: el.required || el.getAttribute('aria-required') === 'true',
        index: idx++
    });
});

// 4. ALL buttons and links (Gemini decides what to click)
document.querySelectorAll('button, input[type="submit"], a[href]').forEach(el => {
    if (isInsideExcludedArea(el)) return;
    let text = (el.innerText || el.value || el.textContent || '').trim();
    if (!text || text.length > 100) return;
    if (!isVisible(el)) return;
    
    // Include buttons and meaningful links
    let tag = el.tagName.toLowerCase();
    let isLink = tag === 'a';
    let href = isLink ? (el.getAttribute('href') || '') : '';
    
    // Skip navigation/social/footer links
    if (isLink) {
        let lower = text.toLowerCase();
        if (['privacy', 'terms', 'cookie', 'sitemap', 'blog', 'careers page',
             'twitter', 'facebook', 'instagram', 'youtube'].some(k => lower.includes(k))) return;
        if (href.startsWith('#') && !href.includes('apply')) return;
    }
    
    elements.push({
        selector: buildSelector(el, idx),
        tag: tag, type: isLink ? 'link' : 'button',
        label: text,
        href: href || undefined,
        index: idx++
    });
});

// 5. Get visible page text (truncated for context)
let bodyText = document.body.innerText || '';
let pageTitle = document.title || '';

return {
    pageTitle: pageTitle,
    pageText: bodyText.substring(0, 3000),
    url: window.location.href,
    elements: elements
};
"""


# ---------------------------------------------------------------------------
#  Main Entry Point — Universal Router
# ---------------------------------------------------------------------------

def process_external_application(driver, application_link, aiClient, ai_provider):
    """
    Universal external application handler.
    Gives Gemini full control of the page — it decides how to apply.
    """
    if not apply_to_external_links:
        print_lg("External apply is disabled. Skipping.")
        return False, "Skipped (Disabled)"

    print_lg(f"External apply starting for: {application_link}")

    # 1. Wait for page load
    try:
        WebDriverWait(driver, 15).until(
            EC.presence_of_element_located((By.TAG_NAME, "body"))
        )
        time.sleep(3)
    except TimeoutException:
        print_lg("Timeout waiting for external page.")
        return False, "Page load timeout"

    # 2. Dismiss popups
    _dismiss_popups(driver)

    # 3. Detect login wall
    is_login, reason = _detect_login_wall(driver)
    if is_login:
        print_lg(f"Login wall detected: {reason}. Skipping.")
        return False, f"Login required: {reason}"

    # 4. Try iframe switch if no elements visible
    in_iframe = False
    has_elements = driver.execute_script(
        "return document.querySelectorAll('input, textarea, select, button').length > 3;"
    )
    if not has_elements:
        in_iframe = _switch_to_form_iframe(driver)

    # 5. Upload resume early
    try:
        _upload_resume(driver)
    except Exception as e:
        print_lg(f"Resume upload attempt: {e}")

    # 6. Give Gemini full page control
    if aiClient:
        result = _gemini_full_page_control(driver, aiClient, ai_provider)
        if in_iframe:
            driver.switch_to.default_content()
        return result

    if in_iframe:
        driver.switch_to.default_content()
    return False, "No AI client available"


# ---------------------------------------------------------------------------
#  GEMINI FULL PAGE CONTROL — Multi-step, Gemini decides everything
# ---------------------------------------------------------------------------

def _gemini_full_page_control(driver, aiClient, ai_provider):
    """
    Give Gemini full control over the page.
    
    Flow:
      1. Extract FULL page content (text + all interactive elements)
      2. Send to Gemini: "Here's the page, here's my resume, apply to this job"
      3. Gemini returns actions: click buttons, fill fields, navigate
      4. Execute actions
      5. If page changed (clicked Apply Now, Next, etc.), loop again
    """
    print_lg(f"Gemini full page control ({ai_provider}) starting...")

    max_steps = 6  # Max pages/steps in multi-step flow
    total_actions = 0
    url_before_start = driver.current_url

    for step in range(max_steps):
        print_lg(f"--- Page Step {step + 1}/{max_steps} ---")

        # Extract full page content
        try:
            page_data = driver.execute_script(EXTRACT_DOM_SCRIPT)
        except Exception as e:
            print_lg(f"DOM extraction failed: {e}")
            return False, f"DOM extraction error: {str(e)}"

        if not page_data or not page_data.get('elements'):
            if step == 0:
                return False, "No interactive elements found on page"
            else:
                print_lg("No more elements — process appears complete.")
                break

        page_title = page_data.get('pageTitle', '')
        page_text = page_data.get('pageText', '')
        page_url = page_data.get('url', '')
        all_elements = page_data.get('elements', [])

        print_lg(f"Page: '{page_title}' | URL: {page_url[:80]} | Elements: {len(all_elements)}")

        # Separate by type for the prompt
        form_fields = [e for e in all_elements if e.get('type') not in ('button', 'link')]
        buttons = [e for e in all_elements if e.get('type') == 'button']
        links = [e for e in all_elements if e.get('type') == 'link']

        # Build the ONE prompt — Gemini gets EVERYTHING and decides
        prompt = f"""You are an AI agent applying to a job on behalf of the applicant.
You are looking at a web page. Your goal: APPLY to this job successfully.

=== CURRENT PAGE ===
Title: {page_title}
URL: {page_url}
Page Content (first 3000 chars):
{page_text[:3000]}

=== APPLICANT'S RESUME & INFO ===
{user_information_all.strip()}

=== INTERACTIVE ELEMENTS ON PAGE ===

Form Fields ({len(form_fields)}):
{json.dumps(form_fields, indent=2) if form_fields else "None found"}

Buttons ({len(buttons)}):
{json.dumps(buttons, indent=2) if buttons else "None found"}

Links ({len(links)}):
{json.dumps(links, indent=2) if links else "None found"}

=== YOUR INSTRUCTIONS ===

Analyze the page and decide what to do:

SCENARIO A — This is a JOB DESCRIPTION page (no form fields):
  → Find and click the "Apply", "Apply Now", or similar button/link
  → Return: [{{"selector": "<css_selector>", "value": "click"}}]

SCENARIO B — This is an APPLICATION FORM page:
  → Fill ALL form fields using the applicant's info
  → For required fields where info is missing, give the MOST SUITABLE optimistic answer
  → At the end, click Submit/Apply/Next/Continue
  → Return all actions as a JSON array

SCENARIO C — This page has NOTHING related to job application:
  → Return: [{{"selector": "SKIP", "value": "Page is not an application form"}}]

RULES:
1. Return ONLY a raw JSON array. No markdown, no explanations.
2. Each item: {{"selector": "<exact CSS selector from above>", "value": "<text to type or 'click'>"}}
3. For radio/checkbox: value = "click"
4. For <select> dropdowns: use EXACT option text from options list
5. For cover letter / "why this job" questions: write 2-3 professional sentences based on the job and resume
6. For questions you're unsure about: pick the MOST OPTIMISTIC reasonable answer
7. YOU MUST FILL ALL REQUIRED FIELDS. Do not leave fields like 'First Name', 'Last Name', 'Email', etc. blank. If required info is not in the resume, guess an optimistic answer.
8. DO NOT fill fields that already have correct values
9. ALWAYS include the Submit/Apply/Next button click at the END

RESPOND WITH ONLY THE JSON ARRAY:"""

        # Call AI — ONE call for entire page
        try:
            response_text = _call_ai(aiClient, ai_provider, prompt)
        except Exception as e:
            print_lg(f"AI call failed: {e}")
            return False, f"AI error: {str(e)}"

        print_lg(f"Gemini response (first 500): {str(response_text)[:500]}")

        # Handle error responses
        if isinstance(response_text, dict) and "error" in response_text:
            print_lg(f"AI returned error: {response_text['error']}")
            return False, f"AI error: {response_text['error']}"

        # Parse response
        actions = _parse_ai_response(response_text)
        if actions is None:
            return False, "Could not parse AI response"

        # Check for SKIP signal
        if len(actions) == 1 and actions[0].get('selector') == 'SKIP':
            print_lg(f"Gemini says skip: {actions[0].get('value')}")
            return False, f"Skipped: {actions[0].get('value')}"

        # Record URL before executing actions
        url_before = driver.current_url

        # Execute ALL actions
        step_actions = 0
        clicked_navigation = False

        for action in actions:
            if not isinstance(action, dict):
                continue
            selector = action.get('selector')
            value = action.get('value')
            if not selector or not value:
                continue

            try:
                el = driver.find_element(By.CSS_SELECTOR, selector)
                driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
                time.sleep(0.3)

                tag = el.tag_name.lower()
                el_type = (el.get_attribute("type") or "").lower()

                if value == "click":
                    driver.execute_script("arguments[0].click();", el)
                    btn_text = (el.text or el.get_attribute("value") or "").lower()
                    if tag in ("button", "a") or el_type in ("submit", "button", "image"):
                        clicked_navigation = True
                    print_lg(f"Clicked: {selector} ('{btn_text[:30]}')")
                elif tag == "select":
                    from selenium.webdriver.support.select import Select
                    sel_obj = Select(el)
                    try:
                        sel_obj.select_by_visible_text(value)
                    except NoSuchElementException:
                        for opt in sel_obj.options:
                            if value.lower() in opt.text.lower():
                                sel_obj.select_by_visible_text(opt.text)
                                break
                    print_lg(f"Selected '{value}' in: {selector}")
                elif el_type in ("radio", "checkbox"):
                    if not el.is_selected():
                        driver.execute_script("arguments[0].click();", el)
                    print_lg(f"Checked: {selector}")
                else:
                    el.clear()
                    el.send_keys(value)
                    print_lg(f"Filled '{value[:30]}...' in: {selector}")

                step_actions += 1
                total_actions += 1
            except Exception as e:
                print_lg(f"Failed action '{selector}': {e}")

        print_lg(f"Step {step + 1}: executed {step_actions} actions.")

        # If we clicked a navigation button, wait and loop for next page
        if clicked_navigation:
            time.sleep(3)
            # Check if page actually changed
            new_url = driver.current_url
            if new_url != url_before:
                print_lg(f"Page changed to: {new_url[:80]}")
                # Re-dismiss popups on new page
                _dismiss_popups(driver)
                # Try to upload resume on new page too
                try:
                    _upload_resume(driver)
                except Exception:
                    pass
                continue
            else:
                # Page didn't change URL but content might have (SPA)
                time.sleep(2)
                continue
        else:
            break

    # Final result
    if total_actions > 0:
        success, msg = _detect_success(driver, url_before_start)
        status = f"Executed {total_actions} actions"
        if success:
            status += f" — {msg}"
        elif msg:
            status += f" — {msg}"
        print_lg(f"Final result: {status}")
        return True, status

    return False, "No actions were executed"


def _parse_ai_response(response_text):
    """Parse AI response into a list of action dicts."""
    try:
        if isinstance(response_text, list):
            return response_text
        if isinstance(response_text, dict):
            if "error" in response_text:
                return None
            return [response_text]
        if isinstance(response_text, str):
            return _extract_json_from_text(response_text)
    except (json.JSONDecodeError, Exception) as e:
        print_lg(f"Failed to parse AI response: {e}")
    return None


# ---------------------------------------------------------------------------
#  AI Call Router
# ---------------------------------------------------------------------------

def _call_ai(aiClient, ai_provider, prompt):
    """Route AI call to the correct provider."""
    if ai_provider == "gemini":
        from modules.ai.geminiConnections import gemini_form_fill, gemini_completion
        result = gemini_form_fill(aiClient, prompt)
        if isinstance(result, list):
            return result
        error_msg = result.get('error', '') if isinstance(result, dict) else str(result)
        print_lg(f"Structured output failed ({error_msg}), retrying with raw text...")
        return gemini_completion(aiClient, prompt)
    elif ai_provider == "openai":
        from modules.ai.openaiConnections import ai_completion
        return ai_completion(aiClient, [{"role": "user", "content": prompt}])
    elif ai_provider == "deepseek":
        from modules.ai.deepseekConnections import deepseek_completion as ds_completion
        return ds_completion(aiClient, [{"role": "user", "content": prompt}])
    else:
        raise ValueError(f"Unsupported AI provider: {ai_provider}")
