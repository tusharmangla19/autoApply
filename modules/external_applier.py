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
from config.personals import first_name, last_name, phone_number, current_city, street, state, zipcode, country
from config.questions import (
    website, linkedIn, default_resume_path, cover_letter, 
    user_information_all, linkedin_headline, linkedin_summary,
    recent_employer, years_of_experience
)
from config.secrets import username as email_address
from modules.helpers import print_lg


# ---------------------------------------------------------------------------
#  Shared Utilities
# ---------------------------------------------------------------------------

def _dismiss_popups(driver):
    """Try to close cookie banners, GDPR popups, chat widgets, etc."""
    dismiss_patterns = [
        # Cookie / GDPR
        "//button[contains(translate(text(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'accept')]",
        "//button[contains(translate(text(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'agree')]",
        "//button[contains(translate(text(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'got it')]",
        "//button[contains(translate(text(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'i understand')]",
        "//button[contains(translate(text(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'close')]",
        # Generic dismiss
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


def _switch_to_form_iframe(driver):
    """
    Detect and switch into iframe containing the application form.
    Returns True if switched into an iframe, False if form is in main document.
    """
    try:
        iframes = driver.find_elements(By.TAG_NAME, "iframe")
        for iframe in iframes:
            try:
                src = (iframe.get_attribute("src") or "").lower()
                title = (iframe.get_attribute("title") or "").lower()
                _id = (iframe.get_attribute("id") or "").lower()
                # Common ATS iframe patterns
                if any(kw in src for kw in ["apply", "application", "greenhouse", "lever", "workday", "icims", "careers", "job"]):
                    driver.switch_to.frame(iframe)
                    print_lg(f"Switched to iframe: src={src[:80]}")
                    return True
                if any(kw in title for kw in ["apply", "application", "job"]):
                    driver.switch_to.frame(iframe)
                    print_lg(f"Switched to iframe: title={title}")
                    return True
                if any(kw in _id for kw in ["apply", "application"]):
                    driver.switch_to.frame(iframe)
                    print_lg(f"Switched to iframe: id={_id}")
                    return True
            except (StaleElementReferenceException, NoSuchFrameException):
                pass
    except Exception as e:
        print_lg(f"iframe detection error: {e}")
    return False


def _build_unique_selector(driver, el_index):
    """Build a unique CSS selector for the element at the given index in the extracted fields array."""
    # This is done JS-side now — see the updated extraction script
    pass


def upload_resume_if_exists(driver, custom_css=None):
    """
    Attempts to find a file input and upload the resume PDF.
    Uses JavaScript fallback for hidden file inputs.
    """
    try:
        resume_abs_path = os.path.abspath(default_resume_path)
        if not os.path.exists(resume_abs_path):
            print_lg(f"Resume not found at {resume_abs_path}")
            return False

        # JS-based approach: find ALL file inputs (even hidden ones)
        file_inputs = driver.execute_script("""
            return Array.from(document.querySelectorAll('input[type="file"]'));
        """)
        
        if custom_css:
            try:
                file_inputs = driver.find_elements(By.CSS_SELECTOR, custom_css)
            except Exception:
                pass

        for f_in in file_inputs:
            try:
                # Make it visible if hidden (Selenium requires this for send_keys)
                driver.execute_script("""
                    arguments[0].style.display = 'block';
                    arguments[0].style.visibility = 'visible';
                    arguments[0].style.opacity = '1';
                    arguments[0].style.height = 'auto';
                    arguments[0].style.width = 'auto';
                    arguments[0].style.position = 'relative';
                """, f_in)
                f_in.send_keys(resume_abs_path)
                print_lg("Successfully uploaded resume!")
                time.sleep(1)
                return True
            except Exception:
                pass
        
        print_lg("No file input found for resume upload.")
        return False
    except Exception as e:
        print_lg(f"Error during resume upload: {e}")
        return False


def _detect_success(driver, timeout=5):
    """
    After clicking submit, check if the page shows a success/thank-you message.
    Returns (True, message) if success detected, (False, None) otherwise.
    """
    success_patterns = [
        "thank you", "thanks for applying", "application received",
        "application submitted", "successfully submitted", "we've received",
        "application has been submitted", "you have applied", "application complete",
        "congratulations", "we got your application"
    ]
    error_patterns = [
        "required field", "please fill", "is required", "invalid",
        "error", "please correct", "missing information"
    ]
    
    try:
        time.sleep(2)  # Wait for page to update after submit
        page_text = driver.find_element(By.TAG_NAME, "body").text.lower()
        
        for pattern in success_patterns:
            if pattern in page_text:
                return True, f"Success detected: '{pattern}'"
        
        for pattern in error_patterns:
            if pattern in page_text:
                return False, f"Form error detected: '{pattern}'"
    except Exception:
        pass
    
    return None, "Could not determine submission status"


def _extract_json_from_text(text):
    """Extract a JSON array from LLM response text, even if surrounded by explanation."""
    if not isinstance(text, str):
        return text
    
    # Remove markdown code blocks
    text = text.replace('```json', '').replace('```', '').strip()
    
    # Try direct parse first
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    
    # Try to find JSON array in the text using regex
    match = re.search(r'\[[\s\S]*\]', text)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass
    
    # Try to find JSON object
    match = re.search(r'\{[\s\S]*\}', text)
    if match:
        try:
            result = json.loads(match.group())
            return [result] if isinstance(result, dict) else result
        except json.JSONDecodeError:
            pass
    
    raise json.JSONDecodeError("Could not extract valid JSON from LLM response", text, 0)


# ---------------------------------------------------------------------------
#  DOM Extraction Script (Enhanced)
# ---------------------------------------------------------------------------

EXTRACT_DOM_SCRIPT = """
let fields = [];
let idx = 0;

function getLabel(el) {
    let labelText = '';
    // Method 1: label[for=id]
    if (el.id) {
        let labelNode = document.querySelector('label[for="' + el.id + '"]');
        if (labelNode) labelText = labelNode.innerText;
    }
    // Method 2: parent label
    if (!labelText) {
        let parentLabel = el.closest('label');
        if (parentLabel) labelText = parentLabel.innerText;
    }
    // Method 3: aria-label
    if (!labelText && el.getAttribute('aria-label')) {
        labelText = el.getAttribute('aria-label');
    }
    // Method 4: aria-labelledby
    if (!labelText && el.getAttribute('aria-labelledby')) {
        let ids = el.getAttribute('aria-labelledby').split(' ');
        labelText = ids.map(id => {
            let node = document.getElementById(id);
            return node ? node.innerText : '';
        }).join(' ');
    }
    // Method 5: placeholder
    if (!labelText && el.placeholder) {
        labelText = el.placeholder;
    }
    // Method 6: previous sibling text
    if (!labelText) {
        let prev = el.previousElementSibling;
        if (prev && (prev.tagName === 'LABEL' || prev.tagName === 'SPAN' || prev.tagName === 'DIV')) {
            labelText = prev.innerText;
        }
    }
    // Method 7: parent div's first text content
    if (!labelText) {
        let parent = el.closest('div');
        if (parent) {
            let label = parent.querySelector('label, span.label, .field-label, .form-label');
            if (label) labelText = label.innerText;
        }
    }
    return labelText.trim().substring(0, 200);
}

function buildSelector(el, index) {
    // Priority 1: ID
    if (el.id) return '#' + CSS.escape(el.id);
    // Priority 2: name + tag
    if (el.name) return el.tagName.toLowerCase() + '[name="' + el.name + '"]';
    // Priority 3: unique data attribute
    for (let attr of el.attributes) {
        if (attr.name.startsWith('data-') && attr.value) {
            let sel = el.tagName.toLowerCase() + '[' + attr.name + '="' + attr.value + '"]';
            if (document.querySelectorAll(sel).length === 1) return sel;
        }
    }
    // Priority 4: type + placeholder combo
    if (el.type && el.placeholder) {
        let sel = el.tagName.toLowerCase() + '[type="' + el.type + '"][placeholder="' + el.placeholder + '"]';
        if (document.querySelectorAll(sel).length === 1) return sel;
    }
    // Priority 5: nth-of-type fallback
    let parent = el.parentElement;
    if (parent) {
        let siblings = Array.from(parent.querySelectorAll(':scope > ' + el.tagName.toLowerCase()));
        let nth = siblings.indexOf(el) + 1;
        let parentSel = '';
        if (parent.id) parentSel = '#' + CSS.escape(parent.id);
        else if (parent.className && typeof parent.className === 'string') {
            let cls = parent.className.trim().split(/\\s+/)[0];
            if (cls) parentSel = parent.tagName.toLowerCase() + '.' + CSS.escape(cls);
        }
        if (parentSel) {
            let sel = parentSel + ' > ' + el.tagName.toLowerCase() + ':nth-of-type(' + nth + ')';
            if (document.querySelectorAll(sel).length === 1) return sel;
        }
    }
    // Priority 6: data-index marker (we stamp it)
    el.setAttribute('data-ext-idx', index.toString());
    return el.tagName.toLowerCase() + '[data-ext-idx="' + index + '"]';
}

function getOptions(el) {
    if (el.tagName === 'SELECT') {
        return Array.from(el.options).map(o => ({value: o.value, text: o.text}));
    }
    return null;
}

// Process inputs (non-hidden, non-file)
document.querySelectorAll('input:not([type="hidden"]):not([type="file"])').forEach(el => {
    if (!el.offsetParent && el.type !== 'radio' && el.type !== 'checkbox') return; // skip truly invisible unless radio/checkbox
    fields.push({
        selector: buildSelector(el, idx),
        tag: 'input',
        type: el.type || 'text',
        label: getLabel(el),
        placeholder: el.placeholder || '',
        value: el.value || '',
        required: el.required || el.getAttribute('aria-required') === 'true',
        index: idx++
    });
});

// Process textareas
document.querySelectorAll('textarea').forEach(el => {
    fields.push({
        selector: buildSelector(el, idx),
        tag: 'textarea',
        type: 'textarea',
        label: getLabel(el),
        placeholder: el.placeholder || '',
        value: el.value || '',
        required: el.required || el.getAttribute('aria-required') === 'true',
        index: idx++
    });
});

// Process selects
document.querySelectorAll('select').forEach(el => {
    fields.push({
        selector: buildSelector(el, idx),
        tag: 'select',
        type: 'select',
        label: getLabel(el),
        options: getOptions(el),
        value: el.value || '',
        required: el.required || el.getAttribute('aria-required') === 'true',
        index: idx++
    });
});

// Process clickable buttons (submit, next, continue)
document.querySelectorAll('button, input[type="submit"]').forEach(el => {
    let btnText = (el.innerText || el.value || '').trim();
    if (!btnText) return;
    let lower = btnText.toLowerCase();
    if (['submit', 'apply', 'next', 'continue', 'send', 'save'].some(k => lower.includes(k))) {
        fields.push({
            selector: buildSelector(el, idx),
            tag: el.tagName.toLowerCase(),
            type: 'button',
            label: btnText,
            index: idx++
        });
    }
});

return fields;
"""


# ---------------------------------------------------------------------------
#  Main Router
# ---------------------------------------------------------------------------

def process_external_application(driver, application_link, aiClient, ai_provider):
    """
    Main router for handling external application URLs.
    """
    if not apply_to_external_links:
        print_lg("External apply is disabled in settings. Skipping form filling.")
        return False, "Skipped (Disabled in settings)"

    print_lg(f"Analyzing external URL for ATS detection: {application_link}")
    
    # Wait for the external page to load
    try:
        WebDriverWait(driver, 15).until(EC.presence_of_element_located((By.TAG_NAME, "body")))
        time.sleep(3)  # Give SPA frameworks time to hydrate
    except TimeoutException:
        print_lg("Timeout waiting for external page to load.")
        return False, "Page load timeout"

    # Dismiss any popups/cookie banners
    _dismiss_popups(driver)

    url = driver.current_url.lower()
    in_iframe = False

    # Route to the right ATS parser
    # Greenhouse and Lever have deterministic parsers (fast + reliable)
    if "greenhouse.io" in url or "boards.greenhouse.io" in url:
        return apply_greenhouse(driver)
    elif "lever.co" in url or "jobs.lever.co" in url:
        return apply_lever(driver)
    else:
        # For ALL other ATS platforms (Workday, iCIMS, custom), use browser-use AI agent
        # browser-use can visually see and interact with any page
        print_lg(f"Using Browser-Use AI agent for: {url}")
        try:
            from modules.browser_use_applier import run_browser_use_apply
            success, msg = run_browser_use_apply(application_link)
            return success, msg
        except ImportError as ie:
            print_lg(f"browser-use not available ({ie}), falling back to manual LLM...")
            # Fallback to manual LLM approach if browser-use isn't installed
            has_form = driver.execute_script("return document.querySelectorAll('form, input, textarea').length > 0;")
            if not has_form:
                in_iframe = _switch_to_form_iframe(driver)
            if aiClient:
                result = apply_with_llm_fallback(driver, aiClient, ai_provider)
                if in_iframe:
                    driver.switch_to.default_content()
                return result
            if in_iframe:
                driver.switch_to.default_content()
            return False, f"Unknown ATS ({url}) and no AI agent available"
        except Exception as e:
            print_lg(f"Browser-Use agent failed: {e}")
            # Fallback to manual LLM
            if aiClient:
                print_lg("Falling back to manual LLM approach...")
                has_form = driver.execute_script("return document.querySelectorAll('form, input, textarea').length > 0;")
                if not has_form:
                    in_iframe = _switch_to_form_iframe(driver)
                result = apply_with_llm_fallback(driver, aiClient, ai_provider)
                if in_iframe:
                    driver.switch_to.default_content()
                return result
            return False, f"Browser-Use failed and no AI fallback: {str(e)[:100]}"


# ---------------------------------------------------------------------------
#  Greenhouse Parser (Fixed)
# ---------------------------------------------------------------------------

def apply_greenhouse(driver):
    """
    Deterministic parser for Greenhouse ATS.
    Updated field names to match modern Greenhouse HTML structure.
    """
    print_lg("Detected Greenhouse ATS. Attempting to fill...")
    try:
        _dismiss_popups(driver)
        
        # 1. Upload Resume
        upload_resume_if_exists(driver, "input[type='file']")

        # 2. Fill standard fields (modern Greenhouse uses job_application[] prefix)
        field_map = [
            # (list of possible CSS selectors, value)
            (["input[name='job_application[first_name]']", "input[name='first_name']", "#first_name"], first_name),
            (["input[name='job_application[last_name]']", "input[name='last_name']", "#last_name"], last_name),
            (["input[name='job_application[email]']", "input[name='email']", "#email"], email_address),
            (["input[name='job_application[phone]']", "input[name='phone']", "#phone"], phone_number),
            (["input[name='job_application[location]']", "input[name='location']"], f"{current_city}, {state}, {country}"),
        ]

        for selectors, val in field_map:
            for sel in selectors:
                try:
                    inp = driver.find_element(By.CSS_SELECTOR, sel)
                    inp.clear()
                    inp.send_keys(val)
                    break
                except NoSuchElementException:
                    continue

        # 3. LinkedIn Profile
        try:
            # Greenhouse uses different patterns for custom fields
            linkedin_xpaths = [
                "//label[contains(translate(text(), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'linkedin')]/following-sibling::input",
                "//label[contains(translate(text(), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'linkedin')]/..//input",
                "//input[contains(@name, 'linkedin')]",
                "//input[contains(@id, 'linkedin')]",
                "//input[contains(@placeholder, 'LinkedIn')]",
            ]
            for xpath in linkedin_xpaths:
                try:
                    els = driver.find_elements(By.XPATH, xpath)
                    for el in els:
                        el.clear()
                        el.send_keys(linkedIn)
                    if els:
                        break
                except Exception:
                    continue
        except Exception:
            pass

        # 4. Portfolio / Website
        try:
            website_xpaths = [
                "//label[contains(translate(text(), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'website')]/following-sibling::input",
                "//label[contains(translate(text(), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'portfolio')]/following-sibling::input",
                "//input[contains(@name, 'website')]",
                "//input[contains(@name, 'portfolio')]",
            ]
            for xpath in website_xpaths:
                try:
                    els = driver.find_elements(By.XPATH, xpath)
                    for el in els:
                        el.clear()
                        el.send_keys(website)
                    if els:
                        break
                except Exception:
                    continue
        except Exception:
            pass

        # 5. Cover Letter textarea
        try:
            cover_xpaths = [
                "//label[contains(translate(text(), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'cover')]/following-sibling::textarea",
                "//label[contains(translate(text(), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'cover')]/..//textarea",
                "//textarea[contains(@name, 'cover')]",
            ]
            for xpath in cover_xpaths:
                try:
                    els = driver.find_elements(By.XPATH, xpath)
                    for el in els:
                        el.clear()
                        el.send_keys(cover_letter.strip())
                    if els:
                        break
                except Exception:
                    continue
        except Exception:
            pass

        # 6. Try submitting
        submit_selectors = [
            "input[type='submit']",
            "button[type='submit']", 
            "button#submit_app",
            "input[value='Submit Application']",
            "button:has(> span:contains('Submit'))",
        ]
        for sel in submit_selectors:
            try:
                submit_btn = driver.find_element(By.CSS_SELECTOR, sel)
                driver.execute_script("arguments[0].scrollIntoView({block:'center'});", submit_btn)
                time.sleep(0.5)
                submit_btn.click()
                print_lg("Filled Greenhouse form successfully and clicked submit.")
                
                success, msg = _detect_success(driver)
                if success:
                    return True, f"Submitted (Greenhouse): {msg}"
                return True, "Filled and Submitted (Greenhouse)"
            except (NoSuchElementException, ElementClickInterceptedException):
                continue
        
        return True, "Filled but no submit button found (Greenhouse)"

    except Exception as e:
        print_lg(f"Failed in Greenhouse parser: {e}")
        return False, f"Greenhouse error: {str(e)}"


# ---------------------------------------------------------------------------
#  Lever Parser (Fixed)
# ---------------------------------------------------------------------------

def apply_lever(driver):
    """
    Deterministic parser for Lever ATS.
    Fixed hardcoded values.
    """
    print_lg("Detected Lever ATS. Attempting to fill...")
    try:
        _dismiss_popups(driver)
        
        # Need to click "Apply for this job" first if it's the landing page
        try:
            apply_btn = driver.find_element(By.CSS_SELECTOR, "a.postings-btn.template-btn-submit")
            apply_btn.click()
            time.sleep(2)
        except Exception:
            pass
        
        # 1. Upload Resume
        upload_resume_if_exists(driver, "input[type='file']")

        # 2. Fill fields (with try/except for each — don't fail all if one missing)
        field_attempts = [
            (By.NAME, "name", f"{first_name} {last_name}"),
            (By.NAME, "email", email_address),
            (By.NAME, "phone", phone_number),
            (By.NAME, "org", recent_employer),  # Fixed: was hardcoded
            (By.NAME, "urls[LinkedIn]", linkedIn),
            (By.NAME, "urls[Portfolio]", website),
            (By.NAME, "urls[Website]", website),
            (By.NAME, "urls[GitHub]", website),
            (By.NAME, "location", f"{current_city}, {state}"),
        ]
        
        for by, name, val in field_attempts:
            try:
                el = driver.find_element(by, name)
                el.clear()
                el.send_keys(val)
            except NoSuchElementException:
                pass
            except Exception as e:
                print_lg(f"Lever field '{name}' error: {e}")

        # 3. Cover letter textarea
        try:
            cover_fields = driver.find_elements(By.CSS_SELECTOR, "textarea[name='comments'], textarea[name='additional']")
            for cf in cover_fields:
                cf.clear()
                cf.send_keys(cover_letter.strip())
        except Exception:
            pass

        # 4. Submit
        submit_selectors = [
            "button[data-qa='btn-submit']",
            "button.postings-btn.template-btn-submit",
            "button[type='submit']",
        ]
        for sel in submit_selectors:
            try:
                submit_btn = driver.find_element(By.CSS_SELECTOR, sel)
                driver.execute_script("arguments[0].scrollIntoView({block:'center'});", submit_btn)
                time.sleep(0.5)
                submit_btn.click()
                print_lg("Filled Lever form successfully and clicked submit.")
                
                success, msg = _detect_success(driver)
                if success:
                    return True, f"Submitted (Lever): {msg}"
                return True, "Filled and Submitted (Lever)"
            except (NoSuchElementException, ElementClickInterceptedException):
                continue

        return True, "Filled (Lever) - submit button not found"

    except Exception as e:
        print_lg(f"Failed in Lever parser: {e}")
        return False, f"Lever error: {str(e)}"


# ---------------------------------------------------------------------------
#  Workday Parser (New - Stub + LLM)
# ---------------------------------------------------------------------------

def apply_workday(driver, aiClient, ai_provider):
    """
    Handler for Workday ATS. Workday typically requires login/account creation.
    If form fields are found, attempts LLM fallback.
    """
    print_lg("Detected Workday ATS.")
    
    _dismiss_popups(driver)
    
    # Check if there's a "Sign In" or "Create Account" requirement
    page_text = driver.find_element(By.TAG_NAME, "body").text.lower()
    if "sign in" in page_text and "create account" in page_text:
        print_lg("Workday requires login/account creation. Cannot auto-apply.")
        return False, "Workday requires account login (manual apply needed)"
    
    # Check for iframes
    in_iframe = _switch_to_form_iframe(driver)
    
    # Try to upload resume first
    upload_resume_if_exists(driver)
    
    # Use LLM fallback for the form
    if aiClient:
        result = apply_with_llm_fallback(driver, aiClient, ai_provider)
        if in_iframe:
            driver.switch_to.default_content()
        return result
    
    if in_iframe:
        driver.switch_to.default_content()
    return False, "Workday ATS detected, AI disabled - manual apply needed"


# ---------------------------------------------------------------------------
#  iCIMS Parser (New - Stub + LLM)
# ---------------------------------------------------------------------------

def apply_icims(driver, aiClient, ai_provider):
    """
    Handler for iCIMS ATS. Often requires login.
    """
    print_lg("Detected iCIMS ATS.")
    
    _dismiss_popups(driver)
    
    page_text = driver.find_element(By.TAG_NAME, "body").text.lower()
    if "sign in" in page_text or "log in" in page_text or "create account" in page_text:
        print_lg("iCIMS requires login/account creation. Cannot auto-apply.")
        return False, "iCIMS requires account login (manual apply needed)"
    
    # Check for iframes (iCIMS heavily uses iframes)
    in_iframe = _switch_to_form_iframe(driver)
    
    upload_resume_if_exists(driver)
    
    if aiClient:
        result = apply_with_llm_fallback(driver, aiClient, ai_provider)
        if in_iframe:
            driver.switch_to.default_content()
        return result
    
    if in_iframe:
        driver.switch_to.default_content()
    return False, "iCIMS ATS detected, AI disabled - manual apply needed"


# ---------------------------------------------------------------------------
#  LLM Fallback (Rewritten)
# ---------------------------------------------------------------------------

def apply_with_llm_fallback(driver, aiClient, ai_provider):
    """
    Universal LLM fallback for unknown ATS domains.
    Enhanced: better DOM extraction, multi-step support, JSON parsing, success detection.
    """
    print_lg(f"Using LLM Fallback ({ai_provider}) for external form...")

    # 1. Upload resume before filling other fields
    try:
        upload_resume_if_exists(driver)
    except Exception:
        pass

    # 2. Multi-step form loop
    max_steps = 5
    total_actions = 0
    
    for step in range(max_steps):
        print_lg(f"--- LLM Fallback: Step {step + 1}/{max_steps} ---")
        
        # Extract form fields from current page
        try:
            fields_json = driver.execute_script(EXTRACT_DOM_SCRIPT)
        except Exception as e:
            print_lg(f"DOM extraction failed: {e}")
            return False, f"DOM extraction error: {str(e)}"
        
        if not fields_json:
            if step == 0:
                return False, "No form fields found on page"
            else:
                print_lg("No more form fields on this page — assuming form is complete.")
                break
        
        # Separate buttons from form fields for the prompt
        form_fields = [f for f in fields_json if f.get('type') != 'button']
        buttons = [f for f in fields_json if f.get('type') == 'button']
        
        if not form_fields and not buttons:
            break
        
        print_lg(f"Extracted {len(form_fields)} fields and {len(buttons)} buttons.")
        
        # 3. Build LLM prompt
        prompt = f"""You are an AI that fills out job application forms. Map user info to CSS selectors.

USER INFO:
- First Name: {first_name}
- Last Name: {last_name}
- Full Name: {first_name} {last_name}
- Email: {email_address}
- Phone: {phone_number}
- LinkedIn: {linkedIn}
- Portfolio/Website: {website}
- City: {current_city}
- State: {state}
- Zip: {zipcode}
- Country: {country}
- Street: {street}
- Current Employer: {recent_employer}
- Years of Experience: {years_of_experience}
- Headline: {linkedin_headline}

FORM FIELDS ON PAGE:
{json.dumps(form_fields, indent=2)}

BUTTONS ON PAGE:
{json.dumps(buttons, indent=2)}

INSTRUCTIONS:
Return ONLY a raw JSON array. No markdown, no explanations.
Each object: {{"selector": "<exact CSS selector from above>", "value": "<what to type>"}}
- For radio/checkbox: use "click" as value
- For select dropdowns: use the EXACT option text to select
- For textareas asking "why apply" or "cover letter": write a brief 2-3 sentence answer
- If you don't know the answer, OMIT that field entirely
- At the END, include the submit/apply/next button with value "click"
- Do NOT include fields that are already filled (check the "value" field)

EXAMPLE:
[
  {{"selector": "#first_name", "value": "{first_name}"}},
  {{"selector": "textarea[name='cover']", "value": "I am excited about this opportunity..."}},
  {{"selector": "button[type='submit']", "value": "click"}}
]
"""
        
        # 4. Call AI
        try:
            response_text = _call_ai(aiClient, ai_provider, prompt)
        except Exception as e:
            print_lg(f"AI call failed: {e}")
            return False, f"AI call error: {str(e)}"
        
        print_lg(f"Raw LLM Response (first 500 chars): {str(response_text)[:500]}")
        
        # 5. Parse JSON response
        try:
            if isinstance(response_text, str):
                actions = _extract_json_from_text(response_text)
            elif isinstance(response_text, list):
                actions = response_text
            elif isinstance(response_text, dict):
                if "error" in response_text:
                    return False, f"AI returned error: {response_text['error']}"
                actions = [response_text]
            else:
                return False, "AI returned an unrecognized format"
        except json.JSONDecodeError as e:
            print_lg(f"Failed to parse LLM JSON: {e}")
            return False, f"JSON parse error: {str(e)}"
        
        # 6. Execute actions
        step_actions = 0
        clicked_next = False
        
        for action in actions:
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
                    if any(kw in btn_text for kw in ["next", "continue", "save"]):
                        clicked_next = True
                elif tag == "select":
                    # Use Selenium Select for dropdowns
                    from selenium.webdriver.support.select import Select
                    sel_obj = Select(el)
                    try:
                        sel_obj.select_by_visible_text(value)
                    except NoSuchElementException:
                        # Try partial match
                        for opt in sel_obj.options:
                            if value.lower() in opt.text.lower():
                                sel_obj.select_by_visible_text(opt.text)
                                break
                elif el_type in ("radio", "checkbox"):
                    if not el.is_selected():
                        driver.execute_script("arguments[0].click();", el)
                else:
                    el.clear()
                    el.send_keys(value)
                
                step_actions += 1
                total_actions += 1
            except Exception as e:
                print_lg(f"Failed action for selector '{selector}': {e}")
        
        print_lg(f"Step {step + 1}: executed {step_actions} actions.")
        
        # If we clicked a "Next" / "Continue" button, wait and loop for next page
        if clicked_next:
            time.sleep(3)
            continue
        else:
            # We clicked Submit or there was no next button — we're done
            break
    
    # 7. Check for success
    if total_actions > 0:
        success, msg = _detect_success(driver)
        status = f"Filled via LLM ({total_actions} fields)"
        if success:
            status += f" - {msg}"
        elif msg:
            status += f" - {msg}"
        print_lg(f"LLM Fallback result: {status}")
        return True, status
    
    return False, "LLM Fallback: no actions were executed"


def _call_ai(aiClient, ai_provider, prompt):
    """Route AI completion call to the correct provider."""
    if ai_provider == "openai":
        from modules.ai.openaiConnections import ai_completion
        return ai_completion(aiClient, [{"role": "user", "content": prompt}])
    elif ai_provider == "gemini":
        from modules.ai.geminiConnections import gemini_completion
        return gemini_completion(aiClient, prompt)
    elif ai_provider == "deepseek":
        from modules.ai.deepseekConnections import deepseek_completion as ds_completion
        return ds_completion(aiClient, [{"role": "user", "content": prompt}])
    else:
        raise ValueError(f"Unsupported AI provider: {ai_provider}")
