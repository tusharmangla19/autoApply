"""
Browser-Use AI Agent for External Job Applications.

Uses the browser-use library to create an AI agent (powered by Gemini)
that can visually see and interact with any ATS webpage to fill out
and submit job application forms.
"""
import asyncio
import os

from browser_use import Agent, Browser, ChatGoogle
from browser_use.tools.views import UploadFileAction

from config.personals import (
    first_name, last_name, phone_number, current_city,
    street, state, zipcode, country, gender, disability_status,
    veteran_status, ethnicity
)
from config.questions import (
    website, linkedIn, default_resume_path, cover_letter,
    user_information_all, linkedin_headline, linkedin_summary,
    recent_employer, years_of_experience, require_visa, us_citizenship
)
from config.secrets import username as email_address, llm_api_key, llm_model
from modules.helpers import print_lg


def _build_user_info_block():
    """Build a structured user info string for the AI agent task."""
    return f"""
APPLICANT INFORMATION (use this to fill the form):
- First Name: {first_name}
- Last Name: {last_name}
- Full Name: {first_name} {last_name}
- Email: {email_address}
- Phone: {phone_number}
- LinkedIn: {linkedIn}
- Portfolio/Website: {website}
- Current City: {current_city}
- Street Address: {street}
- State/Province: {state}
- Zip/Postal Code: {zipcode}
- Country: {country}
- Current Employer: {recent_employer}
- Years of Experience: {years_of_experience}
- Professional Headline: {linkedin_headline}
- Gender: {gender}
- Ethnicity: {ethnicity}
- Disability Status: {disability_status}
- Veteran Status: {veteran_status}
- US Citizenship: {us_citizenship}
- Visa Sponsorship Required: {require_visa}
- Cover Letter: {cover_letter.strip()[:500]}
"""


def _build_task_prompt(application_url, user_info):
    """Build the task prompt that instructs the AI agent what to do."""
    return f"""
You are an AI agent that fills out and submits job application forms.

YOUR GOAL: Navigate to the job application page, fill out ALL form fields with the applicant's information, upload the resume if possible, and submit the application.

APPLICATION URL: {application_url}

{user_info}

INSTRUCTIONS:
1. Navigate to the application URL if not already there.
2. If there are any cookie consent banners, popups, or overlays, dismiss them first.
3. If the page asks you to sign in or create an account, STOP and report that login is required.
4. Scroll through the ENTIRE form first to understand what fields exist.
5. Fill out every field from top to bottom:
   - For text fields: type the appropriate info from the applicant data above
   - For dropdowns/selects: choose the most appropriate option
   - For radio buttons/checkboxes: select the appropriate answer
   - For "Why do you want to work here" or similar open questions: write a brief 2-3 sentence professional response based on the cover letter
   - For file upload fields: upload the resume
   - For fields you're unsure about, make your best guess using the info provided
6. If this is a multi-page form, fill each page and click "Next"/"Continue" to proceed.
7. After filling ALL fields, click the Submit/Apply button.
8. After submitting, verify if a success/confirmation message appears.

IMPORTANT:
- Do NOT skip any required fields
- Do NOT submit the form with empty required fields
- If a field asks for salary expectations, enter a reasonable number
- If a field is about work authorization, answer based on the visa/citizenship info above
- Be methodical: fill one field at a time, from top to bottom
- ALWAYS click Submit/Apply at the end

Report back with: success/failure status and what happened.
"""


async def _run_browser_use_agent(application_url, resume_path):
    """
    Core async function that creates and runs the browser-use agent.
    Returns (success: bool, message: str)
    """
    user_info = _build_user_info_block()
    task = _build_task_prompt(application_url, user_info)
    
    # Resolve resume path
    resume_abs = os.path.abspath(resume_path) if resume_path else None
    has_resume = resume_abs and os.path.exists(resume_abs)
    
    # Configure browser
    browser = Browser(
        headless=False,                # Show the browser so user can watch
        cross_origin_iframes=True,     # Handle iframes (Workday, iCIMS, etc.)
    )
    
    # Configure LLM
    # Priority: Groq (free 14,400 RPD) > ChatBrowserUse > ChatGoogle
    llm = None
    
    # Option 1: Groq (recommended — generous free tier, no billing needed)
    groq_key = getattr(__import__('config.secrets', fromlist=['groq_api_key']), 'groq_api_key', None)
    if not groq_key:
        groq_key = os.environ.get("GROQ_API_KEY")
    
    if groq_key:
        # browser-use has its own ChatOpenAI that includes 'provider' attribute
        from browser_use import ChatOpenAI as BUChatOpenAI
        os.environ["OPENAI_API_KEY"] = groq_key
        llm = BUChatOpenAI(
            model="meta-llama/llama-4-scout-17b-16e-instruct",
            base_url="https://api.groq.com/openai/v1",
            api_key=groq_key,
        )
        print_lg("Using Groq (Llama 4 Scout — free tier, structured output support)")
    else:
        # Option 2: Google Gemini (needs billing enabled for reliable use)
        os.environ["GOOGLE_API_KEY"] = llm_api_key
        browser_use_model = "gemini-2.0-flash"
        print_lg(f"Using ChatGoogle model '{browser_use_model}'")
        print_lg("⚠️  Tip: Add groq_api_key to config/secrets.py for free usage")
        llm = ChatGoogle(model=browser_use_model)
    
    # Set up file paths for resume upload
    available_files = [resume_abs] if has_resume else []
    
    # Create agent
    agent = Agent(
        task=task,
        llm=llm,
        browser=browser,
        available_file_paths=available_files,
        max_actions_per_step=3,
        use_vision=False,             # Use DOM text extraction (works with all models)
    )
    
    try:
        print_lg("🤖 Browser-Use agent starting...")
        history = await agent.run(max_steps=20)
        
        result = history.final_result() if history else None
        
        if result:
            result_lower = str(result).lower()
            # Check for success indicators
            if any(kw in result_lower for kw in ["success", "submitted", "complete", "received", "thank you"]):
                return True, f"Browser-Use agent: {str(result)[:200]}"
            elif any(kw in result_lower for kw in ["login", "sign in", "create account"]):
                return False, f"Login required: {str(result)[:200]}"
            else:
                return True, f"Browser-Use agent completed: {str(result)[:200]}"
        else:
            return False, "Browser-Use agent completed but no result returned"
            
    except Exception as e:
        error_msg = str(e)
        print_lg(f"Browser-Use agent error: {error_msg}")
        return False, f"Browser-Use agent error: {error_msg[:200]}"
    finally:
        try:
            await browser.close()
        except Exception:
            pass


def run_browser_use_apply(application_url, resume_path=None):
    """
    Synchronous wrapper for the browser-use agent.
    Called from external_applier.py or runAiBot.py.
    
    Args:
        application_url: The external job application URL
        resume_path: Path to resume PDF (defaults to config)
    
    Returns:
        tuple: (success: bool, message: str)
    """
    if resume_path is None:
        resume_path = default_resume_path
    
    print_lg(f"🚀 Launching Browser-Use AI agent for: {application_url}")
    
    try:
        # Run the async agent in a new event loop
        # (since the main bot uses synchronous Selenium)
        try:
            loop = asyncio.get_running_loop()
            # If there's already a running loop (unlikely in this context),
            # we need to run in a new thread
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as executor:
                future = executor.submit(
                    asyncio.run,
                    _run_browser_use_agent(application_url, resume_path)
                )
                return future.result(timeout=300)  # 5 min timeout
        except RuntimeError:
            # No running event loop — normal case
            return asyncio.run(
                _run_browser_use_agent(application_url, resume_path)
            )
    except Exception as e:
        print_lg(f"Failed to run Browser-Use agent: {e}")
        return False, f"Browser-Use launch error: {str(e)[:200]}"
