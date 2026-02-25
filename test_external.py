"""
Test script for the external applier module with browser-use integration.

Tests:
1. Browser-Use AI agent with local mock ATS form
2. Browser-Use AI agent with a real job application URL (optional)
"""
import os
import sys
import time


def test_browser_use_mock():
    """Test browser-use agent with local mock ATS HTML form."""
    print("\n" + "=" * 60)
    print("TEST: Browser-Use Agent with Mock ATS Form")
    print("=" * 60)
    
    from modules.browser_use_applier import run_browser_use_apply
    
    mock_path = "file://" + os.path.abspath("mock_ats.html")
    print(f"Target URL: {mock_path}")
    print("Launching Browser-Use agent...\n")
    
    success, msg = run_browser_use_apply(mock_path)
    
    print(f"\n{'✅' if success else '❌'} Result: success={success}")
    print(f"   Message: {msg}")
    
    return success


def test_browser_use_real():
    """Test browser-use agent with a real job application URL."""
    print("\n" + "=" * 60)
    print("TEST: Browser-Use Agent with Real URL")
    print("=" * 60)
    
    # You can replace this with any real external job application URL
    test_url = "https://boards.greenhouse.io/example/jobs/12345"  # Replace with real URL
    
    if "--url" in sys.argv:
        idx = sys.argv.index("--url")
        if idx + 1 < len(sys.argv):
            test_url = sys.argv[idx + 1]
    
    print(f"Target URL: {test_url}")
    print("Launching Browser-Use agent...\n")
    
    from modules.browser_use_applier import run_browser_use_apply
    success, msg = run_browser_use_apply(test_url)
    
    print(f"\n{'✅' if success else '❌'} Result: success={success}")
    print(f"   Message: {msg}")
    
    return success


def test_dom_extraction():
    """Test the DOM extraction script (without AI, just verifies field detection)."""
    print("\n" + "=" * 60)
    print("TEST: DOM Extraction (no AI needed)")  
    print("=" * 60)
    
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from modules.external_applier import EXTRACT_DOM_SCRIPT
    
    chrome_options = Options()
    driver = webdriver.Chrome(options=chrome_options)
    
    mock_path = "file://" + os.path.abspath("mock_ats.html")
    print(f"Loading {mock_path}...")
    driver.get(mock_path)
    time.sleep(1)
    
    fields = driver.execute_script(EXTRACT_DOM_SCRIPT)
    
    print(f"\nExtracted {len(fields)} fields:")
    for f in fields:
        print(f"  [{f.get('type', '?'):10}] label={f.get('label', ''):30} selector={f.get('selector', '?')[:50]}")
    
    labels = [f.get('label', '').lower() for f in fields]
    tags = [f.get('tag', '') for f in fields]
    types = [f.get('type', '') for f in fields]
    
    checks = {
        "Phone field (placeholder)": any('phone' in l for l in labels),
        "LinkedIn (aria-label)": any('linkedin' in l for l in labels),
        "Textarea fields": 'textarea' in tags,
        "Select dropdown": 'select' in tags,
        "Submit button": 'button' in types,
    }
    
    print()
    all_pass = True
    for name, found in checks.items():
        status = "FOUND ✅" if found else "MISSING ❌"
        print(f"  {name}: {status}")
        if not found:
            all_pass = False
    
    driver.quit()
    return all_pass


if __name__ == "__main__":
    print("=" * 60)
    print("External Apply Test Suite")
    print("=" * 60)
    print()
    print("Options:")
    print("  python3 test_external.py              # Run all tests")
    print("  python3 test_external.py --mock        # Mock ATS only")
    print("  python3 test_external.py --dom         # DOM extraction only")
    print("  python3 test_external.py --url <URL>   # Test with real URL")
    print()
    
    if "--dom" in sys.argv:
        test_dom_extraction()
    elif "--mock" in sys.argv:
        test_browser_use_mock()
    elif "--url" in sys.argv:
        test_browser_use_real()
    else:
        # Run DOM extraction test first (no AI needed)
        test_dom_extraction()
        # Then run browser-use with mock form
        test_browser_use_mock()
