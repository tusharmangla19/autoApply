from google import genai
from config.secrets import llm_api_key

client = genai.Client(api_key=llm_api_key)
for m in client.models.list():
    print(m.name, m.version)
