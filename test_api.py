
import os
from dotenv import load_dotenv
from google import genai

load_dotenv()

api_key = os.getenv("GEMINI_API_KEY")

if not api_key:
    print("ERROR: Gemini API key not found in .env")
else:
    try:
        client = genai.Client(api_key=api_key)

        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents="Reply with only the word OK."
        )

        print("GEMINI API TEST SUCCESSFUL!")
        print("Response:", response.text)

    except Exception as exc:
        print("GEMINI API TEST FAILED")
        print("Error type:", type(exc).__name__)
        print("Error details:", str(exc))
