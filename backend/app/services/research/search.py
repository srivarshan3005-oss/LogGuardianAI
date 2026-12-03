"""Pluggable web search adapters. Search results are untrusted provider data.
This module does not fetch result pages; citations therefore identify search
results, not independently fetched/verified page contents.
"""
from __future__ import annotations

import httpx
from app.config import settings

class SearchUnavailable(RuntimeError):
    pass

async def search_web(query: str, *, limit: int = 5) -> dict:
    query = query.strip()
    if not query or len(query) > 500:
        raise ValueError("Search query must contain 1–500 characters")
    limit = max(1, min(int(limit), 10))
    timeout = httpx.Timeout(12.0, connect=4.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        if settings.searxng_base_url:
            base = settings.searxng_base_url.rstrip("/")
            response = await client.get(f"{base}/search", params={"q": query, "format": "json"})
            response.raise_for_status()
            payload = response.json()
            rows = payload.get("results", [])[:limit]
            results = [{"title": str(r.get("title", ""))[:300], "url": str(r.get("url", ""))[:2048],
                        "snippet": str(r.get("content", ""))[:1200], "published": r.get("publishedDate"),
                        "domain": str(r.get("engine", "SearXNG"))[:80]} for r in rows]
            return {"provider": "searxng", "results": results}
        if settings.brave_search_api_key:
            response = await client.get("https://api.search.brave.com/res/v1/web/search",
                params={"q": query, "count": limit},
                headers={"X-Subscription-Token": settings.brave_search_api_key, "Accept": "application/json"})
            response.raise_for_status()
            rows = response.json().get("web", {}).get("results", [])[:limit]
            results = [{"title": str(r.get("title", ""))[:300], "url": str(r.get("url", ""))[:2048],
                        "snippet": str(r.get("description", ""))[:1200], "published": r.get("page_age"),
                        "domain": str(r.get("profile", {}).get("long_name", "Brave"))[:80]} for r in rows]
            return {"provider": "brave", "results": results}
        if settings.tavily_api_key:
            response = await client.post("https://api.tavily.com/search", json={
                "api_key": settings.tavily_api_key, "query": query, "max_results": limit,
                "include_answer": False, "search_depth": "basic"})
            response.raise_for_status()
            rows = response.json().get("results", [])[:limit]
            results = [{"title": str(r.get("title", ""))[:300], "url": str(r.get("url", ""))[:2048],
                        "snippet": str(r.get("content", ""))[:1200], "published": r.get("published_date"),
                        "domain": "Tavily"} for r in rows]
            return {"provider": "tavily", "results": results}
    raise SearchUnavailable("No search provider is configured. Configure SearXNG, Brave Search, or Tavily.")
