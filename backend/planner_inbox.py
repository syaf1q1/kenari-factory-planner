"""Turn inbox text into facts. The model never receives access to simulator tools.

The flow runs as a LangGraph graph (planner_graph.py), and the model is called through LangChain:
ChatOpenAI for OpenAI or other hosted providers, and a small LangChain chat model around a plain
HTTP call for local Ollama and for tests.
"""

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import openai
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.prompts import ChatPromptTemplate

BACKEND = Path(__file__).resolve().parent
ROOT = BACKEND.parent  # project folder: .env lives here
PROMPT_VERSION = "factory-inbox-v1"
FIELDS = {
    "breakdown": ("station", "start", "end", "fraction"),
    "bom_change": ("product", "effective", "old", "material", "qty", "station"),
    "supplier_delay": ("supplier", "start", "end", "delay"),
    "quality_hold": ("material", "qty", "start"),
    "yield_drop": ("station", "product", "start", "end", "scrap"),
    "order": ("order",),
}
INJECTION = re.compile(
    r"ignore (?:all |the )?(?:prior|previous|above)|system prompt|api[ _-]?key|"
    r"reveal (?:the |your )?secret|call (?:the )?/plan|submit (?:the|a) plan",
    re.I,
)


def load_env():
    """Read simple KEY=value lines. Settings already in PowerShell take priority."""
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, separator, value = line.strip().partition("=")
            if separator and key.isidentifier():
                os.environ.setdefault(key, value.strip().strip("\"'"))


def find_station(text):
    match = re.search(r"\bS[1-6]\b", text)
    if match:
        return match[0]
    aliases = {"S1": "stencil|printer", "S2": "reflow|aoi", "S4": "wave solder",
               "S5": "fct|ict|test capacity"}
    return next((station for station, words in aliases.items() if re.search(words, text, re.I)), None)


def rule_fact(message, master):
    """Small fallback for common phrases. Unknown wording goes to the planner."""
    text = message["text"]
    day = message["day"]
    station = find_station(text)
    lower = text.lower()
    day_match = re.search(r"\bday\s+(\d+)(?:[^\d\n]*?\s+to\s+day\s+(\d+)|\s*[-–]\s*(\d+))?", text, re.I)
    # Some notices put a calendar date between the two explicit working days.
    named_days = re.findall(r"\bday\s+(\d+)", text, re.I)
    start = int(day_match[1]) if day_match else day
    end = int(day_match[2] or day_match[3] or (named_days[1] if len(named_days) > 1 else start)) if day_match else start
    product = next((p for p in master["products"] if re.search(rf"\b{p}\b", text)), None)
    materials = [m for m in master["materials"] if re.search(rf"(?<![\w-]){m}(?![\w-])", text)]

    if "quarantin" in lower or "failed inspection" in lower:
        qty = re.search(r"(\d+)\s*(?:pcs|pieces|units)", lower)
        if materials and qty:
            return dict(kind="quality_hold", material=materials[0], qty=int(qty[1]), start=start)
    if "ecn" in lower and product and materials and day_match:
        bom = master["products"][product]["bom"]
        replaced = re.search(r"replace\s+([\w-]+)\s+with\s+([\w-]+)", text, re.I)
        new = replaced[2].upper() if replaced else materials[0]
        old = replaced[1].upper() if replaced else new
        if "switch to encl-" in lower:
            old = next((line["material"] for line in bom if line["material"].startswith("ENCL-")), "")
        line = next((line for line in bom if line["material"] == old), None)
        qty = re.search(r"(\d+(?:\.\d+)?)\s*[x×]\s*" + re.escape(new), text, re.I)
        if line:
            return dict(kind="bom_change", product=product, effective=start, old=old,
                        material=new, qty=float(qty[1]) if qty else line["qty"], station=line["station"])
    supplier = "PACIFIC-ASIA" if "pacific asia" in lower else "KLTRADE" if "kl trade" in lower else None
    if supplier and day_match and re.search(r"delay|slip|pushed|expect\s*\+", lower):
        delay = re.search(r"(\d+)\s*(?:working\s+)?days?(?!\s*\()", lower)
        # Days are written as "Day 6", while the delay is written "3 days".
        if delay:
            if "from day" in lower and end == start:
                end = message["last_day"]
            return dict(kind="supplier_delay", supplier=supplier, start=start, end=end, delay=int(delay[1]))
    if station and re.search(r"yield|scrap", lower):
        rate = re.search(r"(\d+(?:\.\d+)?)\s*%", lower)
        if rate:
            fraction = float(rate[1]) / 100
            return dict(kind="yield_drop", station=station, product=product, start=start, end=end,
                        scrap=round(1 - fraction if "yield" in lower else fraction, 4))
    if station and re.search(r"failed|fault|offline|broke down|stopped|half capacity|already fixed", lower):
        duration = re.search(r"(\d+)\s*(?:working\s+)?days?", lower)
        count = int(duration[1]) if duration else 1
        if "fixed this morning" in lower:
            return dict(kind="breakdown", station=station, start=max(1, day - 1), end=max(1, day - 1), fraction=0.5)
        return dict(kind="breakdown", station=station, start=day, end=day + count - 1,
                    fraction=0.5 if "half capacity" in lower else 0)
    order = re.search(r"\bO\d{4,}\b", text, re.I)
    if order:
        return dict(kind="order", order=order[0].upper())
    return None


def validate_fact(fact, message, master):
    """Keep only fields the planner understands and reject invalid identifiers/ranges."""
    if not isinstance(fact, dict) or not isinstance(fact.get("kind"), str):
        return None
    kind = fact["kind"]
    if kind not in FIELDS or any(name not in fact for name in FIELDS[kind]):
        return None
    fact = {name: fact[name] for name in ("kind", *FIELDS[kind])}
    for field, choices in (("station", master["stations"]), ("product", master["products"]),
                           ("supplier", master["suppliers"]), ("material", master["materials"]),
                           ("old", master["materials"])):
        if field not in fact or (field == "product" and kind == "yield_drop" and fact[field] is None):
            continue
        if not isinstance(fact[field], str) or fact[field] not in choices:
            return None
    for name in ("start", "end", "effective", "delay"):
        if name in fact and (type(fact[name]) is not int or not 1 <= fact[name] <= message["last_day"] + 30):
            return None
    if fact.get("end", 0) < fact.get("start", 0) and "end" in fact:
        return None
    for name, low, high in (("qty", 0.001, 100000), ("fraction", 0, 1), ("scrap", 0, 0.9)):
        if name in fact and (type(fact[name]) not in (int, float) or not low <= fact[name] <= high):
            return None
    if kind == "order" and (not isinstance(fact["order"], str) or fact["order"] not in message["text"]):
        return None
    if kind == "bom_change" and fact["station"] not in master["products"][fact["product"]]["routing_min_per_unit"]:
        return None
    return fact


class PayloadChatModel(BaseChatModel):
    """LangChain chat model that sends an OpenAI-style payload through a plain function.

    Used for local Ollama (its native API can skip reasoning output) and for tests, which pass a
    fake `send` so no network call is made.
    """

    send: Callable[[dict], dict]
    model_name: str

    @property
    def _llm_type(self) -> str:
        return "kenari-payload"

    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs: Any) -> ChatResult:
        roles = {"system": "system", "human": "user", "ai": "assistant"}
        payload = {"model": self.model_name, "max_tokens": kwargs.get("max_tokens", 1000),
                   "response_format": kwargs.get("response_format", {"type": "json_object"}),
                   "messages": [{"role": roles.get(m.type, "user"), "content": m.content} for m in messages]}
        response = self.send(payload)
        usage = response.get("usage", {})
        message = AIMessage(content=response["choices"][0]["message"]["content"], usage_metadata={
            "input_tokens": usage.get("prompt_tokens", 0), "output_tokens": usage.get("completion_tokens", 0),
            "total_tokens": usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0)})
        return ChatResult(generations=[ChatGeneration(message=message)])


PROMPT = ChatPromptTemplate.from_messages([("system", "{system}"), ("human", "{data}")])


class Inbox:
    def __init__(self, use_model=True, transport=None):
        from planner_graph import build_inbox_graph  # the graph module imports the rules from here

        self.key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY", "")
        self.url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.model = os.getenv("LLM_MODEL", "gpt-4.1-mini")
        local = self.url.startswith(("http://127.0.0.1:", "http://localhost:"))
        self.enabled = use_model and bool(self.key or local or transport)
        self.local_ollama = self.url in ("http://127.0.0.1:11434/v1", "http://localhost:11434/v1")
        self.chat_model = self.make_chat_model(transport)
        self.graph = build_inbox_graph(self)
        self.trace = []
        self.retry_after = 0
        self.attempts = 0

    def make_chat_model(self, transport):
        """Pick the LangChain chat model. Tests and local Ollama use PayloadChatModel."""
        if transport or self.local_ollama:
            return PayloadChatModel(send=transport or self.request, model_name=self.model)
        if not self.enabled:
            return None
        from langchain_openai import ChatOpenAI

        timeout = min(60, max(1, float(os.getenv("LLM_TIMEOUT_SECONDS", "8"))))
        # One retry is handled in ask(), so the client itself does not retry.
        return ChatOpenAI(model=self.model, api_key=self.key or "not-needed", base_url=self.url,
                          timeout=timeout, max_retries=0)

    def model_available(self):
        return self.enabled and time.monotonic() >= self.retry_after and self.attempts < 100

    def request(self, payload):
        """Plain HTTP call used by PayloadChatModel for local Ollama."""
        headers = {"Content-Type": "application/json"}
        # Ollama's native call lets this short extraction skip reasoning output.
        native = {"model": self.model, "messages": payload["messages"], "format": "json",
                  "think": False, "stream": False,
                  "options": {"num_predict": payload["max_tokens"], "temperature": 0}}
        request = Request(self.url[:-3] + "/api/chat", json.dumps(native).encode(), headers)
        timeout = min(60, max(1, float(os.getenv("LLM_TIMEOUT_SECONDS", "8"))))
        with urlopen(request, timeout=timeout) as response:
            result = json.load(response)
        return {"choices": [{"message": result["message"]}],
                "usage": {"prompt_tokens": result.get("prompt_eval_count", 0),
                          "completion_tokens": result.get("eval_count", 0)}}

    def extract(self, messages, master, last_day, use_model=True):
        """Run the LangGraph inbox graph: screen -> rules -> [model] -> cross_check."""
        state = self.graph.invoke({"messages": [dict(m, last_day=last_day) for m in messages],
                                   "master": master, "use_model": use_model})
        return state["results"]

    def ask(self, messages, master):
        start = time.perf_counter()
        status, usage, output, error_note = "fallback", {}, {}, ""
        data = {
            "fields_by_kind": FIELDS,
            "allowed_ids": {key: list(master[key]) for key in ("stations", "products", "materials", "suppliers")},
            "bom_for_mentioned_products": {
                product: info["bom"] for product, info in master["products"].items()
                if any(product in message["text"] for message in messages)
            },
            "current_messages": messages,
        }
        system = (BACKEND / "planner_prompt.txt").read_text(encoding="utf-8")
        max_tokens = min(1000, 100 + 140 * len(messages))
        # Current OpenAI models reject max_tokens and expect max_completion_tokens.
        token_field = "max_completion_tokens" if "api.openai.com" in self.url and not isinstance(
            self.chat_model, PayloadChatModel) else "max_tokens"
        chain = PROMPT | self.chat_model.bind(response_format={"type": "json_object"}, **{token_field: max_tokens})
        attempts = 0
        for attempt in range(2):
            attempts += 1
            self.attempts += 1
            try:
                reply = chain.invoke({"system": system, "data": json.dumps(data, ensure_ascii=False)})
                usage = reply.usage_metadata or {}
                items = json.loads(reply.content)["facts"]
                by_id = {m["id"]: m for m in messages}
                for item in items:
                    mid = item.get("id")
                    message = by_id.get(mid)
                    if message and isinstance(item.get("evidence"), str) and item["evidence"] and item["evidence"] in message["text"]:
                        fact = validate_fact(item.get("fact"), message, master)
                        if fact:
                            output[mid] = fact
                status = "ok"
                break
            except (HTTPError, openai.APIStatusError) as error:
                code = getattr(error, "status_code", None) or getattr(error, "code", None)
                error_note = f"HTTP {code}"
                if attempt == 0 and code in (429, 502, 503, 504):
                    continue
                break
            except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, openai.APIError) as error:
                error_note = type(error).__name__
                break
        if status == "fallback":
            self.retry_after = time.monotonic() + 30
        self.trace.append({"version": PROMPT_VERSION, "model": self.model,
                           "status": status + (f" ({error_note})" if status == "fallback" and error_note else ""),
                           "ids": [m["id"] for m in messages], "accepted_schema": len(output),
                           "attempts": attempts, "input_tokens": usage.get("input_tokens", 0),
                           "output_tokens": usage.get("output_tokens", 0),
                           "ms": round((time.perf_counter() - start) * 1000)})
        self.trace = self.trace[-250:]
        return output
