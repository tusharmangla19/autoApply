from google import genai
from google.genai import types as genai_types
from config.secrets import llm_model, llm_api_key
from config.settings import showAiErrorAlerts
from modules.helpers import print_lg, critical_error_log, convert_to_json
from modules.ai.prompts import *
from pyautogui import confirm
from typing import Literal, Optional


def gemini_create_client():
    """
    Configures the new google.genai Gemini client.
    * Returns a configured Gemini client object or None if an error occurs.
    """
    try:
        print_lg("Configuring Gemini client (new SDK)...")
        if not llm_api_key or "YOUR_API_KEY" in llm_api_key:
            raise ValueError("Gemini API key is not set. Please set it in `config/secrets.py`.")
        
        client = genai.Client(api_key=llm_api_key)
        
        print_lg("---- SUCCESSFULLY CONFIGURED GEMINI CLIENT! ----")
        print_lg(f"Using Model: {llm_model}")
        print_lg("Check './config/secrets.py' for more details.\n")
        print_lg("---------------------------------------------")
        
        return client
    except Exception as e:
        error_message = f"Error occurred while configuring Gemini client. Make sure your API key and model name are correct."
        critical_error_log(error_message, e)
        global showAiErrorAlerts
        if showAiErrorAlerts:
            if "Pause AI error alerts" == confirm(f"{error_message}\n{str(e)}", "Gemini Connection Error", ["Pause AI error alerts", "Okay Continue"]):
                showAiErrorAlerts = False
        return None


def gemini_completion(client, prompt: str, is_json: bool = False) -> dict | str:
    """
    Generates content using the google.genai Gemini client.
    * Takes in `client` - The Gemini client object.
    * Takes in `prompt` of type `str` - The prompt to send to the model.
    * Takes in `is_json` of type `bool` - Whether to expect a JSON response.
    * Returns the response as a string or a dictionary.
    """
    if not client:
        raise ValueError("Gemini client is not available!")

    try:
        print_lg(f"Calling Gemini API for completion...")
        
        response = client.models.generate_content(
            model=llm_model,
            contents=prompt,
        )

        if not response or not response.text:
             raise ValueError("The response from the Gemini API was empty. This might be due to the safety filters blocking the prompt. The prompt was:\n" + prompt)

        result = response.text

        if is_json:
            # Clean the response to remove Markdown formatting
            if result.startswith("```json"):
                result = result[7:]
            if result.endswith("```"):
                result = result[:-3]
            
            return convert_to_json(result)
        
        return result
    except Exception as e:
        critical_error_log(f"Error occurred while getting Gemini completion!", e)
        return {"error": str(e)}


def gemini_extract_skills(client, job_description: str) -> list[str] | None:
    """
    Extracts skills from a job description using the Gemini model.
    * Takes in `client` - The Gemini client object.
    * Takes in `job_description` of type `str`.
    * Returns a `dict` object representing JSON response.
    """
    try:
        print_lg("Extracting skills from job description using Gemini...")
        prompt = extract_skills_prompt.format(job_description) + "\n\nImportant: Respond with only the JSON object, without any markdown formatting or other text."
        return gemini_completion(client, prompt, is_json=True)
    except Exception as e:
        critical_error_log("Error occurred while extracting skills with Gemini!", e)
        return {"error": str(e)}

def gemini_answer_question(
    client,
    question: str, options: list[str] | None = None, 
    question_type: Literal['text', 'textarea', 'single_select', 'multiple_select'] = 'text', 
    job_description: str = None, about_company: str = None, user_information_all: str = None
) -> str:
    """
    Answers a question using the Gemini API.
    """
    try:
        print_lg(f"Answering question using Gemini AI: {question}")
        user_info = user_information_all or ""
        prompt = ai_answer_prompt.format(user_info, question)

        if options and (question_type in ['single_select', 'multiple_select']):
            options_str = "OPTIONS:\n" + "\n".join([f"- {option}" for option in options])
            prompt += f"\n\n{options_str}"
            if question_type == 'single_select':
                prompt += "\n\nPlease select exactly ONE option from the list above."
            else:
                prompt += "\n\nYou may select MULTIPLE options from the list above if appropriate."
        
        if job_description:
            prompt += f"\n\nJOB DESCRIPTION:\n{job_description}"
        
        if about_company:
            prompt += f"\n\nABOUT COMPANY:\n{about_company}"

        return gemini_completion(client, prompt)
    except Exception as e:
        critical_error_log("Error occurred while answering question with Gemini!", e)
        return {"error": str(e)}


def gemini_form_fill(client, prompt: str) -> list[dict] | dict:
    """
    Calls Gemini with a structured JSON schema to fill a job application form.
    Uses native response_mime_type='application/json' + response_schema to guarantee
    valid JSON output — no markdown fences, no regex parsing needed.

    Returns a list of {selector, value} action dicts on success,
    or {"error": str} on failure.
    """
    if not client:
        return {"error": "Gemini client is not available!"}

    # Define the schema inline using genai_types
    # Each action is: {selector: CSS selector string, value: what to fill/click}
    action_schema = genai_types.Schema(
        type=genai_types.Type.ARRAY,
        items=genai_types.Schema(
            type=genai_types.Type.OBJECT,
            properties={
                "selector": genai_types.Schema(type=genai_types.Type.STRING),
                "value":    genai_types.Schema(type=genai_types.Type.STRING),
            },
            required=["selector", "value"],
        )
    )

    try:
        print_lg("Calling Gemini API with structured JSON schema for form filling...")
        response = client.models.generate_content(
            model=llm_model,
            contents=prompt,
            config=genai_types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=action_schema,
            ),
        )

        if not response or not response.text:
            return {"error": "Empty response from Gemini structured-output call"}

        import json
        actions = json.loads(response.text)
        print_lg(f"Gemini returned {len(actions)} form actions (structured output).")
        return actions

    except Exception as e:
        critical_error_log("Error in gemini_form_fill structured output!", e)
        # Fall back to raw text completion so the caller can try regex parsing
        return {"error": str(e)}

