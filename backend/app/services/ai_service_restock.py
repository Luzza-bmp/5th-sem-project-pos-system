import os
from pathlib import Path
from dotenv import load_dotenv
from groq import Groq

# Explicitly point to backend/.env regardless of which subfolder you run the script from
env_path = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(dotenv_path=env_path)


# Automatically reads os.environ.get("GROQ_API_KEY")
client = Groq(api_key=os.getenv("GROQ_API_KEY"))

chat_completion = client.chat.completions.create(
    messages=[
        {
            "role": "user",
            "content": "What is the best way to restock inventory in a retail store?",
        }
    ],
    model="openai/gpt-oss-120b",
)

print(chat_completion.choices[0].message.content)
