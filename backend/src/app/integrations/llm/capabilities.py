"""Read-only model bounds, discovered lazily without a paid completion probe."""

import asyncio
import time
from dataclasses import replace
from urllib.parse import urlsplit

import httpx

from app.core import clock
from app.modules.ai_usage.contracts import Capability

REQUEST_OUTPUT_CAP = 16384
MAX_CONTEXT_TOKENS = 2**31 - 1


def unavailable(reason):
    return Capability("unverified", 0, 0, "max_tokens", False, status_reason=reason)


def _bound(values):
    values = [value for value in values if value is not None]
    if not values:
        return None
    if any(type(value) is not int or not 1 <= value <= MAX_CONTEXT_TOKENS for value in values):
        raise ValueError
    if len(set(values)) != 1:
        raise ValueError
    return values[0]


def _model_capability(model, raw):
    rows = raw.get("data") if isinstance(raw, dict) else None
    if not isinstance(rows, list):
        return unavailable("metadata_missing")
    matches = [row for row in rows if isinstance(row, dict) and row.get("id") == model]
    if len(matches) != 1:
        return unavailable("model_not_found")
    row = matches[0]
    details, provider = row.get("capabilities", {}), row.get("top_provider", {})
    details = {} if details is None else details
    provider = {} if provider is None else provider
    if not isinstance(details, dict) or not isinstance(provider, dict):
        return unavailable("metadata_invalid")
    try:
        context = _bound(
            [
                row.get("context_length"),
                row.get("context_window"),
                details.get("contextWindow"),
                provider.get("context_length"),
            ]
        )
        maximum = _bound(
            [
                row.get("max_output_tokens"),
                details.get("maxOutput"),
                provider.get("max_completion_tokens"),
            ]
        )
        parameters = row.get("supported_parameters")
        if parameters is None:
            parameter = "max_tokens"
        elif not isinstance(parameters, list):
            return unavailable("metadata_invalid")
        elif "max_tokens" in parameters:
            parameter = "max_tokens"
        elif "max_completion_tokens" in parameters:
            parameter = "max_completion_tokens"
        else:
            return unavailable("output_limit_unsupported")
        if context is None or maximum is None:
            return replace(
                unavailable("metadata_missing"),
                context_window=context,
                max_output_tokens=maximum,
                output_parameter=parameter,
                source="models",
            )
        return Capability(
            "openai_text",
            context,
            min(REQUEST_OUTPUT_CAP, maximum, context),
            parameter,
            True,
            context_window=context,
            max_output_tokens=maximum,
            source="models",
        )
    except ValueError:
        return unavailable("metadata_invalid")


class CapabilityDiscovery:
    """Cache per configured endpoint/model; serialize lookups within this process."""

    def __init__(self, base_url, model, fetch):
        self.base_url, self.model, self.fetch = base_url, model, fetch
        self._lock = asyncio.Lock()
        self._expires = 0
        self._value = unavailable("not_checked")

    async def get(self):
        if time.monotonic() < self._expires:
            return self._value
        async with self._lock:
            if time.monotonic() < self._expires:
                return self._value
            try:
                value = _model_capability(self.model, await self.fetch())
            except (httpx.HTTPError, TimeoutError):
                value = unavailable("provider_unavailable")
            except (ValueError, RecursionError):
                value = unavailable("metadata_invalid")
            # This catalog applies only to the documented direct provider contract,
            # never to a proxy alias with unknown bounds.
            root = urlsplit(self.base_url)
            if (
                root.scheme == "https"
                and root.hostname == "api.deepseek.com"
                and root.port in (None, 443)
                and root.path.rstrip("/") in {"", "/v1"}
                and self.model in {"deepseek-flash", "deepseek-v4-flash"}
            ):
                if value.ready:
                    value = replace(value, profile="deepseek_flash_text")
                elif (
                    value.status_reason == "metadata_missing"
                    and value.source == "models"
                    and value.context_window is None
                    and value.max_output_tokens is None
                ):
                    value = Capability(
                        "deepseek_flash_text",
                        1048576,
                        REQUEST_OUTPUT_CAP,
                        value.output_parameter,
                        True,
                        context_window=1048576,
                        max_output_tokens=393216,
                        source="catalogue",
                    )
            self._value = replace(value, checked_at=clock.utcnow())
            self._expires = time.monotonic() + (60 if value.ready else 5)
            return self._value
