"""AI photo recognition: provider calls (ported from Wine Tracker) and the
category-driven prompt."""
import json
from datetime import date

from catalog import coerce

_AI_OPENAI_COMPAT = {
    "openai": {
        "key_opt": "openai_api_key", "model_opt": "openai_model",
        "default_model": "gpt-5.5", "base_url": None,
        "token_kwarg": "max_completion_tokens",
    },
    "openrouter": {
        "key_opt": "openrouter_api_key", "model_opt": "openrouter_model",
        "default_model": "anthropic/claude-opus-4.8",
        "base_url": "https://openrouter.ai/api/v1",
        "token_kwarg": "max_completion_tokens",
    },
    "openai_compatible": {
        "key_opt": "openai_compatible_api_key", "model_opt": "openai_compatible_model",
        "default_model": "", "base_url_opt": "openai_compatible_base_url",
        "key_fallback": "none",
        "token_kwarg": "max_tokens",
    },
    "minimax": {
        "key_opt": "minimax_api_key", "model_opt": "minimax_model",
        "default_model": "MiniMax-M3", "base_url": "https://api.minimaxi.chat/v1",
        "token_kwarg": "max_tokens",
    },
    "mistral": {
        "key_opt": "mistral_api_key", "model_opt": "mistral_model",
        "default_model": "mistral-medium-latest", "base_url": "https://api.mistral.ai/v1",
        "token_kwarg": "max_tokens",
    },
}

_AI_PROVIDERS = {"anthropic", "ollama", *_AI_OPENAI_COMPAT}

# Generous, because reasoning models spend part of it before answering.
_AI_MAX_OUTPUT_TOKENS = 16000


def _call_ai_anthropic(messages, system_prompt, opts, image_b64, media_type, timeout=None):
    """Call the Anthropic API with chat-shaped messages and an optional image."""
    import anthropic
    api_key = opts.get("anthropic_api_key", "").strip()
    model = opts.get("anthropic_model", "claude-opus-5-6").strip() or "claude-opus-5-6"
    client = anthropic.Anthropic(api_key=api_key, **({"timeout": timeout} if timeout else {}))
    if image_b64 and messages and messages[-1]["role"] == "user":
        last = messages[-1]
        messages = messages[:-1] + [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": image_b64}},
            {"type": "text", "text": last["content"]},
        ]}]
    kwargs = {"model": model, "max_tokens": _AI_MAX_OUTPUT_TOKENS, "messages": messages}
    if system_prompt:
        kwargs["system"] = system_prompt
    message = client.messages.create(**kwargs)
    return "".join(block.text for block in message.content if block.type == "text")


def _call_ai_ollama(messages, system_prompt, opts, image_b64, media_type, timeout=None):
    """Call a local Ollama API with chat-shaped messages and an optional image."""
    import requests as req
    host = opts.get("ollama_host", "http://localhost:11434").strip().rstrip("/")
    model = opts.get("ollama_model", "llama3.2-vision").strip() or "llama3.2-vision"
    if image_b64 and messages and messages[-1]["role"] == "user":
        last = messages[-1]
        messages = messages[:-1] + [{"role": "user", "content": last["content"], "images": [image_b64]}]
    if system_prompt:
        messages = [{"role": "system", "content": system_prompt}] + messages
    response = req.post(
        f"{host}/api/chat",
        json={"model": model, "messages": messages, "stream": False},
        timeout=timeout or 120,
    )
    response.raise_for_status()
    return response.json()["message"]["content"]


def _call_ai_openai_compat(provider, messages, system_prompt, opts, image_b64, media_type, timeout=None):
    """Call an OpenAI-compatible API, parameterized by _AI_OPENAI_COMPAT."""
    from openai import OpenAI
    cfg = _AI_OPENAI_COMPAT[provider]
    api_key = opts.get(cfg["key_opt"], "").strip() or cfg.get("key_fallback", "")
    model = opts.get(cfg["model_opt"], "").strip() or cfg["default_model"]
    if "base_url_opt" in cfg:
        base_url = opts.get(cfg["base_url_opt"], "").strip().rstrip("/")
    else:
        base_url = cfg["base_url"]
    client = OpenAI(api_key=api_key, base_url=base_url, **({"timeout": timeout} if timeout else {}))
    if image_b64 and messages and messages[-1]["role"] == "user":
        last = messages[-1]
        messages = messages[:-1] + [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{image_b64}"}},
            {"type": "text", "text": last["content"]},
        ]}]
    if system_prompt:
        messages = [{"role": "system", "content": system_prompt}] + messages
    response = client.chat.completions.create(
        model=model,
        messages=messages,
        **{cfg["token_kwarg"]: _AI_MAX_OUTPUT_TOKENS},
    )
    return response.choices[0].message.content


def _call_ai(provider, messages, system_prompt, opts, image_b64=None, media_type=None, timeout=None):
    """Dispatch a chat-shaped request to the configured AI provider.

    timeout (seconds) overrides the provider default; local
    CPU-only models can take minutes per photo.
    """
    if provider == "anthropic":
        return _call_ai_anthropic(messages, system_prompt, opts, image_b64, media_type, timeout)
    if provider == "ollama":
        return _call_ai_ollama(messages, system_prompt, opts, image_b64, media_type, timeout)
    if provider in _AI_OPENAI_COMPAT:
        return _call_ai_openai_compat(provider, messages, system_prompt, opts, image_b64, media_type, timeout)
    raise ValueError(f"Unknown AI provider: {provider}")


def is_configured(opts):
    provider = opts.get("ai_provider", "none")
    if provider == "anthropic":
        return bool(opts.get("anthropic_api_key"))
    if provider == "ollama":
        return bool(opts.get("ollama_host"))
    if provider == "openai_compatible":
        return bool(opts.get("openai_compatible_base_url") and opts.get("openai_compatible_model"))
    cfg = _AI_OPENAI_COMPAT.get(provider)
    return bool(cfg and opts.get(cfg["key_opt"]))


def build_prompt(category, fields):
    spec = []
    for field in fields:
        line = {"key": field["key"], "label": field["label"], "type": field["type"]}
        if field["options"]:
            line["options"] = field["options"]
        if field["unit"]:
            line["unit"] = field["unit"]
        spec.append(line)
    return f"""The photo shows an item for the collection "{category['name']}".
Identify it and fill in the fields below. Today is {date.today().isoformat()}.

Fields:
{json.dumps(spec, ensure_ascii=False, indent=1)}

Rules:
- Return ONLY a JSON object: {{"name": "<{category['name_label']}>", "data": {{"<key>": <value>}}}}
- Use what is visible, plus facts you reliably know about exactly this item.
- Leave out every field you are not sure about. Never guess prices, dates, codes,
  storage locations, condition or personal opinions.
- select: exactly one of the options. tags: a list of short strings.
- date and expiry: YYYY-MM-DD. year and expiry_year: a number. bool: true or false.
- number and price: a plain number in the given unit, without the unit.
- Write free text in German (Swiss spelling, "ss" instead of "ß"); keep proper names as they are."""


def parse_answer(raw, fields):
    """Turn the model answer into (name, data), dropping values that do not fit."""
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON in the answer")
    answer = json.loads(raw[start:end + 1])
    values = answer.get("data")
    if not isinstance(values, dict):
        values = {}
    data = {}
    for field in fields:
        try:
            value = coerce(field["type"], values.get(field["key"]))
        except ValueError:
            continue
        if field["type"] == "select" and value not in field["options"]:
            continue
        if value is not None:
            data[field["key"]] = value
    name = answer.get("name")
    return (name.strip()[:300] if isinstance(name, str) else ""), data


def analyze(opts, category, fields, image_b64, media_type):
    prompt = build_prompt(category, fields)
    raw = _call_ai(opts["ai_provider"], [{"role": "user", "content": prompt}], None, opts,
                   image_b64=image_b64, media_type=media_type, timeout=180)
    return parse_answer(raw or "", fields)
