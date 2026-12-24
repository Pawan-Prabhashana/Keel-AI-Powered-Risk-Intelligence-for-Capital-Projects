"""News search for models that have no web search of their own.

Uses Tavily, which answers a limited number of searches without a key and
1,000 a month with a free one.
"""

import logging
from typing import Any, Dict, List, Optional

import httpx2
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

URL = "https://api.tavily.com/search"
MAX_RESULTS = 5
SNIPPET_LENGTH = 700


class SearchUnavailable(Exception):
    """The search service refused, failed or could not be reached."""


class NewsQuery(BaseModel):
    query: str = Field(min_length=3, max_length=300, description=(
        "A few specific words, for example: port strike Hamburg December"))


class NewsSearch:
    def __init__(self, api_key: Optional[str] = None,
                 http: Optional[httpx2.AsyncClient] = None):
        self._headers = ({"Authorization": f"Bearer {api_key}"} if api_key
                         else {"X-Tavily-Access-Mode": "keyless"})
        self._http = http

    async def __call__(self, query: str) -> List[Dict[str, Any]]:
        """News from the last month as {title, url, published, text}."""
        body = {"query": query, "topic": "news", "time_range": "month",
                "max_results": MAX_RESULTS}
        try:
            if self._http is not None:
                response = await self._http.post(URL, json=body, headers=self._headers)
            else:
                async with httpx2.AsyncClient(timeout=30) as http:
                    response = await http.post(URL, json=body, headers=self._headers)
            # Over the keyless limit the service replies with advice instead of results.
            results = response.json().get("results") if response.status_code == 200 else None
        except (httpx2.HTTPError, ValueError, AttributeError) as error:
            raise SearchUnavailable(type(error).__name__) from error
        if not isinstance(results, list):
            logger.warning("News search returned %s: %s", response.status_code,
                           response.text[:300])
            raise SearchUnavailable(f"status {response.status_code}")
        return [{"title": r.get("title"), "url": r["url"], "published": r.get("published_date"),
                 "text": (r.get("content") or "")[:SNIPPET_LENGTH]}
                for r in results if r.get("url")]
