"""One small optional provider factory; no provider code in retrieval."""
import os


def get_chat_model(provider=None, model=None):
    provider = (provider or os.getenv('LLM_PROVIDER', 'gemini')).strip().lower()
    model = model or os.getenv('LLM_MODEL')
    if not model:
        raise ValueError('Set LLM_MODEL to an available tool-capable model ID')
    if provider == 'nebius':
        key = os.getenv('NEBIUS_API_KEY')
        if not key:
            raise ValueError('Set NEBIUS_API_KEY locally')
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model=model, api_key=key,
                          base_url='https://api.tokenfactory.nebius.com/v1/',
                          temperature=0, max_retries=0, timeout=20,
                          max_tokens=1024, use_responses_api=False)
    if provider != 'gemini':
        raise ValueError('LLM_PROVIDER must be gemini or nebius')
    key = os.getenv('GEMINI_API_KEY') or os.getenv('GOOGLE_API_KEY')
    if not model or not key:
        raise ValueError('Set LLM_MODEL and GEMINI_API_KEY in the process environment')
    from langchain_google_genai import ChatGoogleGenerativeAI
    return ChatGoogleGenerativeAI(model=model, api_key=key, temperature=0,
                                  max_retries=0, timeout=20, max_output_tokens=1024)
