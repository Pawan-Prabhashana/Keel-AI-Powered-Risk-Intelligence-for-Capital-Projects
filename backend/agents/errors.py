"""Plain explanations for provider failures."""

import anthropic

from agents.llm import ProviderError
from agents.news import SearchUnavailable


def explain(error: Exception) -> str:
    """What to tell the user when a model or search provider fails."""
    if isinstance(error, SearchUnavailable):
        return "The news search is unavailable or over its free limit. See TAVILY_API_KEY."
    if isinstance(error, ProviderError):
        return _explain_provider(error)
    if isinstance(error, anthropic.AuthenticationError):
        return "Anthropic rejected the API key. Check ANTHROPIC_API_KEY."
    if isinstance(error, anthropic.NotFoundError):
        return "The configured model is not available on this key. Check ANTHROPIC_MODEL."
    if isinstance(error, anthropic.RateLimitError):
        return "Anthropic is rate limiting this key. Try again in a minute."
    if isinstance(error, anthropic.BadRequestError) and "credit" in str(error).lower():
        return "This Anthropic account is out of credit."
    if isinstance(error, anthropic.APIConnectionError):
        return "Could not reach Anthropic. Check the network connection."
    return "The language model request failed. The server log has the details."


def _explain_provider(error: ProviderError) -> str:
    # Gemini answers 400, not 401, to a key it does not recognise.
    if error.status in (401, 403) or (error.status == 400 and "api key" in str(error).lower()):
        return f"{error.provider} rejected the API key. Check GEMINI_API_KEY or LLM_API_KEY."
    if error.status == 404:
        return f"{error.provider} does not offer the configured model. Check LLM_MODEL."
    if error.daily_quota:
        return f"Today's free {error.provider} quota is used up. Try again tomorrow."
    if error.status == 429:
        return f"{error.provider} is rate limiting this key. Try again in a minute."
    if error.status == 0:
        return f"Could not reach {error.provider}. Check the network connection."
    return "The language model request failed. The server log has the details."
