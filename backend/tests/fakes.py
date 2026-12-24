"""A stand-in for the Anthropic client that plays back scripted responses."""

from types import SimpleNamespace


def text(value):
    return SimpleNamespace(type="text", text=value)


def tool_use(name, arguments, identifier="call_1"):
    return SimpleNamespace(type="tool_use", id=identifier, name=name, input=arguments)


def search_results(*urls):
    return SimpleNamespace(type="web_search_tool_result",
                           content=[SimpleNamespace(url=url) for url in urls])


def reply(*blocks, stop_reason=None):
    stop = stop_reason or (
        "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn")
    return SimpleNamespace(content=list(blocks), stop_reason=stop, model="fake-model",
                           usage=SimpleNamespace(input_tokens=100, output_tokens=20))


class _Stream:
    def __init__(self, response):
        self._response = response

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    @property
    def text_stream(self):
        async def pieces():
            for block in self._response.content:
                if block.type == "text":
                    for word in block.text.split(" "):
                        yield word + " "
        return pieces()

    async def get_final_message(self):
        return self._response


class FakeAnthropic:
    """`script` is a list of replies, or a function from the request to a reply."""

    def __init__(self, script):
        self.script = script
        self.requests = []
        self.messages = SimpleNamespace(create=self._create, stream=self._open)

    def _next(self, request):
        self.requests.append({**request, "messages": list(request["messages"])})
        result = self.script(request) if callable(self.script) else self.script.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    async def _create(self, **request):
        return self._next(request)

    def _open(self, **request):
        return _Stream(self._next(request))
