"""Access to a language model.

Keel's agents speak the Anthropic Messages format. `ChatCompletions` offers the
part of that client they use on top of any OpenAI-style chat completions
endpoint, which covers Gemini, Groq, OpenRouter and a local Ollama.
"""

import asyncio
import json
import logging
import re
import uuid
from types import SimpleNamespace
from typing import Any, AsyncIterator, Dict, List, Optional
from urllib.parse import urlsplit

import anthropic
import httpx2

from config.settings import Settings

logger = logging.getLogger(__name__)

ATTEMPTS = 4
LONGEST_WAIT = 65.0
STOP_REASONS = {"length": "max_tokens", "tool_calls": "tool_use"}

# The JSON schema keywords that every provider accepts. The rest are dropped:
# tool input is validated again when it arrives.
SCHEMA_KEYS = ("type", "description", "enum", "required", "minimum", "maximum")

PROVIDERS = {
    "generativelanguage.googleapis.com": "Gemini",
    "api.groq.com": "Groq",
    "openrouter.ai": "OpenRouter",
}


class ProviderError(Exception):
    """A request the provider refused or never answered. `status` is 0 if unreachable."""

    def __init__(self, provider: str, status: int, message: str):
        super().__init__(f"{provider} returned {status}: {message}")
        self.provider = provider
        self.status = status
        self.daily_quota = status == 429 and bool(re.search(r"per_?day", message, re.I))


def simplify_schema(schema: Dict[str, Any], definitions: Optional[Dict] = None) -> Dict[str, Any]:
    """Inlines references and keeps only widely supported keywords."""
    definitions = definitions or schema.get("$defs", {})
    if "$ref" in schema:
        schema = {**definitions[schema["$ref"].rsplit("/", 1)[-1]],
                  **{k: v for k, v in schema.items() if k != "$ref"}}
    if "anyOf" in schema:
        # Optional[X] becomes X. Leaving the field out already means null.
        options = [o for o in schema["anyOf"] if o.get("type") != "null"]
        schema = {**options[0], **{k: v for k, v in schema.items() if k != "anyOf"}}
    simple = {k: schema[k] for k in SCHEMA_KEYS if k in schema}
    if "properties" in schema:
        simple["properties"] = {
            name: simplify_schema(child, definitions)
            for name, child in schema["properties"].items()}
    if "items" in schema:
        simple["items"] = simplify_schema(schema["items"], definitions)
    return simple


def _function(tool: Dict[str, Any]) -> Dict[str, Any]:
    function = {"name": tool["name"], "description": tool["description"]}
    schema = simplify_schema(tool["input_schema"])
    if schema.get("properties"):
        function["parameters"] = schema
    return {"type": "function", "function": function}


def _wire_messages(system: Any, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not isinstance(system, str):
        system = "\n\n".join(block["text"] for block in system)
    wire: List[Dict[str, Any]] = [{"role": "system", "content": system}]
    for message in messages:
        content = message["content"]
        if isinstance(content, str):
            wire.append({"role": message["role"], "content": content})
        elif message["role"] == "assistant":
            text = "".join(b.text for b in content if b.type == "text")
            calls = [b.wire for b in content if b.type == "tool_use"]
            wire.append({"role": "assistant", "content": text or None,
                         **({"tool_calls": calls} if calls else {})})
        else:
            wire += [{"role": "tool", "tool_call_id": result["tool_use_id"],
                      "content": result["content"]} for result in content]
    return wire


def _tool_block(call: Dict[str, Any]) -> SimpleNamespace:
    function = call["function"]
    try:
        arguments = json.loads(function.get("arguments") or "{}")
    except json.JSONDecodeError:
        arguments = None
    if not isinstance(arguments, dict):
        # Validation then tells the model what is missing. The provider would
        # reject the conversation if the broken text were sent back.
        arguments = {}
        function = {**function, "arguments": "{}"}
    identifier = call.get("id") or f"call_{uuid.uuid4().hex[:12]}"
    # Sent back as received: Gemini attaches a signature that it checks.
    wire = {**{k: v for k, v in call.items() if k != "index"},
            "id": identifier, "type": "function", "function": function}
    return SimpleNamespace(type="tool_use", id=identifier, name=function["name"],
                           input=arguments, wire=wire)


def _response(text: str, calls: List[Dict[str, Any]], finish: Optional[str], model: str,
              usage: Optional[Dict[str, Any]]) -> SimpleNamespace:
    content = [SimpleNamespace(type="text", text=text)] if text else []
    content += [_tool_block(call) for call in calls]
    usage = usage or {}
    return SimpleNamespace(
        content=content, model=model, stop_reason=STOP_REASONS.get(finish or "", "end_turn"),
        usage=SimpleNamespace(input_tokens=usage.get("prompt_tokens") or 0,
                              output_tokens=usage.get("completion_tokens") or 0))


def _merge_calls(calls: List[Dict[str, Any]], deltas: List[Dict[str, Any]]) -> None:
    """Adds streamed fragments to `calls`.

    OpenAI identifies fragments by index. Gemini may leave the index out, or
    repeat it, and sends each call whole. A new id or a missing index together
    with a function name therefore starts a new call.
    """
    for delta in deltas:
        function = delta.get("function") or {}
        index, identifier = delta.get("index"), delta.get("id")
        slot = next((c for c in reversed(calls) if c.get("index") == index), None)
        if slot is None or (function.get("name")
                            and (index is None or (identifier and identifier != slot.get("id")))):
            calls.append({**delta, "function": {"name": function.get("name") or "",
                                                "arguments": function.get("arguments") or ""}})
            continue
        slot["function"]["arguments"] += function.get("arguments") or ""
        slot.update({k: v for k, v in delta.items() if k not in ("function", "index") and v})


class _Stream:
    def __init__(self, client: "ChatCompletions", request: Dict[str, Any]):
        self._client = client
        self._request = request
        self._http: Optional[httpx2.Response] = None
        self._final: Optional[SimpleNamespace] = None

    async def __aenter__(self) -> "_Stream":
        self._http = await self._client.send(self._request, stream=True)
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self._http.aclose()

    @property
    def text_stream(self) -> AsyncIterator[str]:
        return self._read()

    async def _read(self) -> AsyncIterator[str]:
        text, finish, usage, model = "", None, None, self._request["model"]
        calls: List[Dict[str, Any]] = []
        try:
            async for line in self._http.aiter_lines():
                if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                    continue
                chunk = json.loads(line[5:])
                if isinstance(chunk, list):
                    chunk = chunk[0]
                if "error" in chunk:
                    raise ProviderError(self._client.provider, 502, json.dumps(chunk["error"]))
                usage, model = chunk.get("usage") or usage, chunk.get("model") or model
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    finish = choice.get("finish_reason") or finish
                    _merge_calls(calls, delta.get("tool_calls") or [])
                    if delta.get("content"):
                        text += delta["content"]
                        yield delta["content"]
        except httpx2.HTTPError as error:
            raise ProviderError(self._client.provider, 0, type(error).__name__) from error
        self._final = _response(text, calls, finish, model, usage)

    async def get_final_message(self) -> SimpleNamespace:
        if self._final is None:
            async for _ in self._read():
                pass
        return self._final


class ChatCompletions:
    """The parts of `anthropic.AsyncAnthropic` that Keel uses."""

    def __init__(self, base_url: str, api_key: str, timeout: float,
                 http: Optional[httpx2.AsyncClient] = None):
        self.url = f"{base_url.rstrip('/')}/chat/completions"
        host = urlsplit(base_url).hostname or base_url
        self.provider = PROVIDERS.get(host, host)
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._http = http or httpx2.AsyncClient(timeout=timeout)
        self.messages = SimpleNamespace(create=self._create, stream=self._stream)

    @staticmethod
    def _body(model: str, max_tokens: int, system: Any, messages: List[Dict[str, Any]],
              tools: List[Dict[str, Any]],
              tool_choice: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return {"model": model, "max_tokens": max_tokens,
                "messages": _wire_messages(system, messages),
                "tools": [_function(t) for t in tools],
                **({"tool_choice": tool_choice["type"]} if tool_choice else {})}

    async def _create(self, **request: Any) -> SimpleNamespace:
        response = await self.send(self._body(**request))
        data = response.json()
        choice = data["choices"][0]
        message = choice.get("message") or {}
        return _response(message.get("content") or "", message.get("tool_calls") or [],
                         choice.get("finish_reason"), data.get("model") or request["model"],
                         data.get("usage"))

    def _stream(self, **request: Any) -> _Stream:
        return _Stream(self, {**self._body(**request), "stream": True,
                              "stream_options": {"include_usage": True}})

    async def send(self, body: Dict[str, Any], stream: bool = False) -> httpx2.Response:
        """Posts a request, waiting out short rate limits and outages."""
        for attempt in range(1, ATTEMPTS + 1):
            try:
                response = await self._http.send(
                    self._http.build_request("POST", self.url, json=body, headers=self._headers),
                    stream=stream)
                if response.status_code == 200:
                    return response
                detail = (await response.aread()).decode("utf-8", "replace")
                await response.aclose()
                error = ProviderError(self.provider, response.status_code, detail[:2000])
                wait = _retry_after(response, detail)
            except httpx2.HTTPError as failure:
                error, wait = ProviderError(self.provider, 0, type(failure).__name__), None
            retryable = error.status in (0, 429) or error.status >= 500
            wait = 2.0 ** attempt if wait is None else wait + 1
            if not retryable or error.daily_quota or attempt == ATTEMPTS or wait > LONGEST_WAIT:
                raise error
            logger.info("%s returned %s; trying again in %.0fs", self.provider, error.status, wait)
            await asyncio.sleep(wait)
        raise AssertionError("unreachable")


def _retry_after(response: httpx2.Response, detail: str) -> Optional[float]:
    """The wait the provider asks for, from the header or Gemini's error details."""
    header = response.headers.get("retry-after", "")
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*", header) or re.search(
        r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', detail)
    return float(match.group(1)) if match else None


def make_client(settings: Settings, timeout: float) -> Any:
    """The configured provider's client, or None without a key."""
    if settings.llm_api_key:
        return ChatCompletions(settings.llm_base_url, settings.llm_api_key, timeout)
    if settings.anthropic_api_key:
        return anthropic.AsyncAnthropic(
            api_key=settings.anthropic_api_key, max_retries=3, timeout=timeout)
    return None


# What agents may raise when the provider fails.
MODEL_ERRORS = (anthropic.APIError, ProviderError)
