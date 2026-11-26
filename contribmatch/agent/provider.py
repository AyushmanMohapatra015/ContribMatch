"""One small optional provider factory; no provider code in retrieval."""
import os


def get_chat_model():
    if os.getenv('LLM_PROVIDER', 'gemini') != 'gemini':
        raise ValueError('Only gemini is configured; another provider requires a tested adapter')
    model = os.getenv('LLM_MODEL')
    key = os.getenv('GEMINI_API_KEY') or os.getenv('GOOGLE_API_KEY')
    if not model or not key:
        raise ValueError('Set LLM_MODEL and GEMINI_API_KEY in the process environment')
    from langchain_google_genai import ChatGoogleGenerativeAI
    return ChatGoogleGenerativeAI(model=model, api_key=key, temperature=0,
                                  max_retries=0, timeout=20)
