import os
from dotenv import load_dotenv
from google import genai

def get_genai_client() -> genai.Client:
    load_dotenv()
    p = os.getenv("GOOGLE_CLOUD_PROJECT")
    l = os.getenv("GOOGLE_CLOUD_LOCATION", "global")
    if not p:
        raise RuntimeError("Missing GOOGLE_CLOUD_PROJECT in .env")
    return genai.Client(vertexai=True, project=p, location=l)
