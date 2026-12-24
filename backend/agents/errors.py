"""Plain explanations for model provider failures."""

import anthropic


def explain(error: Exception) -> str:
    """What to tell the user when the model provider fails."""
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
