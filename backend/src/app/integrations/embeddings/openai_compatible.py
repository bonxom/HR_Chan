"""Metered OpenAI-compatible ``/embeddings`` transport sized for the pgvector columns."""

import hashlib
import math
import re
from decimal import Decimal

import httpx

from app.integrations.llm.metered import run_metered
from app.integrations.llm.metering import current_ai_call_context
from app.integrations.llm.openai_compatible import (
    MAX_RESPONSE_BYTES,
    _api_root,
    _json_object,
    _private_request,
)
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.ai_usage.contracts import AiAccountingUnavailable, Capability, Operation
from app.modules.ai_usage.rules import normalize_usage
from app.modules.applications.screening_contracts import ReasonCode

# Must match the Vector(...) columns on job_postings and cv_submissions.
EMBEDDING_DIMENSIONS = 1536
# Byte-level tokenizers rarely exceed one token per character, so this keeps a request
# under the metered input ceiling without a tokenizer dependency.
DEFAULT_MAX_CHARS = 4000


class OpenAICompatibleEmbeddingClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        timeout: float = 10.0,
        max_input_tokens: int = 8192,
        max_chars: int = DEFAULT_MAX_CHARS,
        transport: httpx.AsyncBaseTransport | None = None,
        meter=None,
    ) -> None:
        root = _api_root(base_url)
        if not api_key.strip() or not model.strip():
            raise ValueError("Embedding API key and model are required")
        if not math.isfinite(timeout) or not 0 < timeout <= 120:
            raise ValueError("Embedding timeout must be positive and at most 120 seconds")
        if not 0 < max_input_tokens <= 2**31 - 1 or max_chars <= 0:
            raise ValueError("Embedding input limits must be positive")
        self.model = model.strip()
        self.provider_key = hashlib.sha256(root.encode()).hexdigest()
        self._url = root + "/embeddings"
        self._timeout = timeout
        self._max_chars = min(max_chars, max_input_tokens)
        self._meter = meter
        # Embedding prices are input-only and need no /models discovery; output is a
        # vector, so one nominal output token keeps reservations positive.
        self._capability = Capability(
            profile="embedding",
            input_ceiling=max_input_tokens,
            output_cap=1,
            output_parameter="none",
            ready=True,
            source="static",
        )
        self._accounting_tasks: set = set()
        self._client = httpx.AsyncClient(
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def embed(self, text: str, *, operation: Operation) -> list[float]:
        if self._meter is None:
            raise AiAccountingUnavailable()
        context = current_ai_call_context()
        payload = {
            "model": self.model,
            "input": text[: self._max_chars],
            "dimensions": EMBEDDING_DIMENSIONS,
        }
        return await run_metered(
            self._meter,
            self._accounting_tasks,
            context=context,
            operation=operation,
            provider_key=self.provider_key,
            model=self.model,
            capability=self._capability,
            duration=self._timeout,
            send=lambda accounting: self._request(payload, accounting),
        )

    async def _request(self, payload: dict, accounting: dict) -> list[float]:
        token = _private_request.set(True)
        try:
            async with self._client.stream(
                "POST", self._url, json=payload, timeout=self._timeout
            ) as response:
                status = response.status_code
                if status in {408, 429} or 500 <= status < 600:
                    raise ScreeningProviderError(ReasonCode.PROVIDER_UNAVAILABLE, retryable=True)
                if status != 200:
                    raise ScreeningProviderError(ReasonCode.PROVIDER_REJECTED)
                body = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                        raise ScreeningProviderError(ReasonCode.INVALID_AI_OUTPUT)
                    body.extend(chunk)
            reply = _json_object(bytes(body))
            reported = reply.get("model")
            if isinstance(reported, str) and re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9._:/@+\-]{0,199}", reported
            ):
                accounting["reported_model"] = reported
            usage = reply.get("usage")
            if isinstance(usage, dict) and "prompt_tokens" in usage:
                accounting["usage"] = normalize_usage(
                    {
                        "prompt_tokens": usage["prompt_tokens"],
                        "completion_tokens": 0,
                        "total_tokens": usage.get("total_tokens"),
                    },
                    writes_are_separate=True,
                )
            data = reply["data"]
            if not isinstance(data, list) or len(data) != 1:
                raise ValueError("Expected one embedding")
            vector = data[0]["embedding"]
            if not isinstance(vector, list) or len(vector) != EMBEDDING_DIMENSIONS:
                raise ValueError("Unexpected embedding size")
            result = []
            for value in vector:
                # _json_object parses JSON floats as Decimal.
                if isinstance(value, bool) or not isinstance(value, int | Decimal):
                    raise ValueError("Non-numeric embedding value")
                number = float(value)
                if not math.isfinite(number):
                    raise ValueError("Nonfinite embedding value")
                result.append(number)
            return result
        except (TimeoutError, httpx.TransportError):
            raise ScreeningProviderError(ReasonCode.PROVIDER_UNAVAILABLE, retryable=True) from None
        except (ValueError, KeyError, IndexError, TypeError, httpx.DecodingError):
            raise ScreeningProviderError(ReasonCode.INVALID_AI_OUTPUT) from None
        finally:
            _private_request.reset(token)
