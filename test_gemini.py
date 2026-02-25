import sys
from modules.ai.geminiConnections import gemini_create_client, gemini_completion

client = gemini_create_client()
if client:
    res = gemini_completion(client, "Say hello", is_json=False)
    print("Response:", res)
else:
    print("Client creation failed.")
