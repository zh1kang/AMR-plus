"""mini-swe-agent model that calls OpenAI models through a ChatGPT subscription (Codex login).

Mirrors agent-code's `codex_chatgpt` auth mode: the Responses API at the Codex backend, no output cap,
no reasoning override, `store: false`. It reads `$CODEX_HOME/auth.json` on every request and never
refreshes or rewrites it; an expired login is an error. Cost is computed from reported tokens at
litellm's API prices for the model, so per-scan dollar budgets apply even though no API bill accrues.
"""

import base64
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import litellm
import requests
from pydantic import BaseModel

from minisweagent.exceptions import FormatError
from minisweagent.models import GLOBAL_MODEL_STATS
from minisweagent.models.utils.actions_toolcall import (
    BASH_TOOL,
    format_toolcall_observation_messages,
    parse_toolcall_actions,
)

ENDPOINT = "https://chatgpt.com/backend-api/codex/responses"
TOOL = {"type": "function", **BASH_TOOL["function"]}


class AuthenticationError(Exception):
    pass


class RateLimitError(Exception):
    pass


class APIConnectionError(Exception):
    pass


class BadRequestError(Exception):
    pass


class CodexModelConfig(BaseModel):
    model_name: str
    model_kwargs: dict[str, Any] = {}
    observation_template: str = (
        "{% if output.exception_info %}<exception>{{output.exception_info}}</exception>\n{% endif %}"
        "<returncode>{{output.returncode}}</returncode>\n<output>\n{{output.output}}</output>"
    )
    format_error_template: str = "{{ error }}"
    max_attempts: int = 8
    read_timeout: int = 600


def _jwt_claims(token):
    try:
        payload = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except Exception:
        return {}


def _headers():
    auth_file = Path(os.getenv("CODEX_HOME", Path.home() / ".codex")) / "auth.json"
    try:
        tokens = json.loads(auth_file.read_text())["tokens"]
        access = tokens["access_token"]
    except Exception as error:
        raise AuthenticationError(f"No ChatGPT tokens in {auth_file}; run `codex login`. ({error})") from None
    if (expires := _jwt_claims(access).get("exp")) and expires <= time.time() + 60:
        raise AuthenticationError("The Codex ChatGPT login has expired; open Codex or run `codex login`.")
    claims = _jwt_claims(tokens.get("id_token") or "").get("https://api.openai.com/auth", {})
    headers = {"Authorization": f"Bearer {access}", "Content-Type": "application/json",
               "Accept": "text/event-stream"}
    if account := tokens.get("account_id") or claims.get("chatgpt_account_id"):
        headers["ChatGPT-Account-ID"] = account
    if claims.get("chatgpt_account_is_fedramp"):
        headers["X-OpenAI-Fedramp"] = "true"
    return headers


def _to_responses(messages):
    instructions, items = [], []
    for message in messages:
        role, content = message["role"], message.get("content") or ""
        if role == "system":
            instructions.append(content)
        elif role == "user":
            items.append({"type": "message", "role": "user", "content": [{"type": "input_text", "text": content}]})
        elif role == "tool":
            items.append({"type": "function_call_output", "call_id": message["tool_call_id"], "output": content})
        elif role == "assistant":
            if content:
                items.append({"type": "message", "role": "assistant",
                              "content": [{"type": "output_text", "text": content}]})
            for call in message.get("tool_calls") or []:
                items.append({"type": "function_call", "call_id": call["id"], "name": call["function"]["name"],
                              "arguments": call["function"]["arguments"]})
    return "\n\n".join(instructions), items


def _stream(response):
    output, final = [], None
    for raw in response.iter_lines():
        line = raw.decode("utf-8", errors="replace")
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        event = json.loads(data)
        kind = event.get("type")
        if kind == "response.output_item.done":
            output.append(event["item"])
        elif kind in {"response.completed", "response.incomplete"}:
            final = event["response"]
            break
        elif kind in {"response.failed", "error"}:
            detail = json.dumps(event.get("response", {}).get("error") or event)[:500]
            raise APIConnectionError(f"Codex stream failed: {detail}")
    if final is None:
        raise APIConnectionError("Codex stream ended without a completed response")
    return output, final


class CodexResponsesModel:
    def __init__(self, **kwargs):
        self.config = CodexModelConfig(**kwargs)
        self.price = litellm.model_cost.get(self.config.model_name)
        if not self.price:
            raise ValueError(f"litellm has no price for {self.config.model_name}")

    def _post(self, body):
        delay = 2.0
        for attempt in range(1, self.config.max_attempts + 1):
            try:
                with requests.post(ENDPOINT, headers=_headers(), json=body, stream=True,
                                   timeout=(30, self.config.read_timeout)) as response:
                    if response.status_code in (401, 403):
                        raise AuthenticationError(f"{response.status_code}: {response.text[:500]}")
                    if response.status_code == 429 or response.status_code >= 500:
                        retry_after = response.headers.get("Retry-After")
                        error = (RateLimitError if response.status_code == 429 else APIConnectionError)(
                            f"{response.status_code}: {response.text[:300]}")
                        wait = float(retry_after) if retry_after and retry_after.isdigit() else delay
                    elif response.status_code != 200:
                        raise BadRequestError(f"{response.status_code}: {response.text[:500]}")
                    else:
                        return _stream(response)
            except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError,
                    APIConnectionError) as failure:
                error, wait = APIConnectionError(str(failure)), delay
            if attempt == self.config.max_attempts:
                raise error
            time.sleep(min(wait, 120))
            delay = min(delay * 2, 120)

    def _cost(self, usage):
        cached = (usage.get("input_tokens_details") or {}).get("cached_tokens") or 0
        fresh = (usage.get("input_tokens") or 0) - cached
        read = self.price.get("cache_read_input_token_cost") or self.price["input_cost_per_token"]
        return (fresh * self.price["input_cost_per_token"] + cached * read
                + (usage.get("output_tokens") or 0) * self.price["output_cost_per_token"])

    def query(self, messages, **kwargs):
        instructions, items = _to_responses(messages)
        body = {"model": self.config.model_name, "instructions": instructions, "input": items, "tools": [TOOL],
                "tool_choice": "auto", "parallel_tool_calls": False, "stream": True, "store": False,
                "include": [], **self.config.model_kwargs, **kwargs}
        output, final = self._post(body)
        usage = final.get("usage") or {}
        cost = self._cost(usage)
        GLOBAL_MODEL_STATS.add(cost)
        record = {"id": final.get("id"), "status": final.get("status"), "output": output, "usage": {
            "prompt_tokens": usage.get("input_tokens", 0), "completion_tokens": usage.get("output_tokens", 0),
            "total_tokens": usage.get("total_tokens", 0),
            "prompt_tokens_details": {"cached_tokens": (usage.get("input_tokens_details") or {}).get("cached_tokens", 0)},
            "completion_tokens_details": {
                "reasoning_tokens": (usage.get("output_tokens_details") or {}).get("reasoning_tokens", 0)},
        }} if usage else {"id": final.get("id"), "status": final.get("status"), "output": output}
        text = "\n".join(part.get("text", "") for item in output if item.get("type") == "message"
                         for part in item.get("content") or [] if part.get("type") == "output_text")
        calls = [item for item in output if item.get("type") == "function_call"]
        tool_calls = [{"id": c["call_id"], "type": "function",
                       "function": {"name": c["name"], "arguments": c.get("arguments") or "{}"}} for c in calls]
        try:
            actions = parse_toolcall_actions(
                [SimpleNamespace(id=c["id"], function=SimpleNamespace(**c["function"])) for c in tool_calls],
                format_error_template=self.config.format_error_template,
                template_kwargs={"finish_reason": final.get("status")})
        except FormatError as error:
            error.messages[0]["extra"].update(cost=cost, response=record)
            raise
        return {"role": "assistant", "content": text, "tool_calls": tool_calls,
                "extra": {"actions": actions, "response": record, "cost": cost, "timestamp": time.time()}}

    def format_message(self, **kwargs):
        return kwargs

    def format_observation_messages(self, message, outputs, template_vars=None):
        return format_toolcall_observation_messages(
            actions=message.get("extra", {}).get("actions", []), outputs=outputs,
            observation_template=self.config.observation_template, template_vars=template_vars)

    def get_template_vars(self, **kwargs):
        return self.config.model_dump()

    def serialize(self):
        return {"info": {"config": {"model": self.config.model_dump(mode="json"),
                                    "model_type": f"{self.__class__.__module__}.{self.__class__.__name__}"}}}
