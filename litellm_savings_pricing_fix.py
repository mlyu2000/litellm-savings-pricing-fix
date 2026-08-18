"""Restore prompt-compression / prompt-caching dollar savings on the LiteLLM proxy.

WHY THIS EXISTS
---------------
``litellm.proxy.spend_tracking.savings.compute_savings_spend`` prices the tokens
that compression removed by calling::

    _input_and_cache_read_cost(model, custom_llm_provider)
        -> litellm.get_model_info(model=<PUBLIC model_name>, ...)

For a deployment with custom (operator-supplied) pricing, ``Router`` registers
that pricing under two keys in ``litellm.model_cost``:

  1. the deployment's UUID  -> full pricing kept
  2. ``{provider}/{model}`` -> run through ``shared_backend_model_info()``, which
     deliberately DROPS every per-deployment pricing field

The PUBLIC ``model_name`` (what the spend log records, and therefore what the
savings code looks up) is never registered with pricing at all. For a model that
also has no entry in LiteLLM's built-in cost map -- i.e. any self-hosted or
custom model -- ``get_model_info`` raises, ``_input_and_cache_read_cost``
"falls open" to ``(0.0, 0.0)``, and::

    compression = saved_tokens * 0.0 == 0.0

So the Cost Optimization dashboard reports "$0.00" next to a perfectly correct
non-zero "N tokens compressed". Actual billing (``spend``) is unaffected because
it reads the deployment object directly rather than the cost map.

WHAT THIS DOES
--------------
Mirrors each deployment's pricing onto its PUBLIC ``model_name`` key in
``litellm.model_cost`` -- the key the savings code actually looks up -- taking
the numbers from the deployment itself. It invents no prices: a deployment with
no custom pricing is skipped, so nothing is ever over-reported.

Deployments live in the DB (``STORE_MODEL_IN_DB``) and are loaded asynchronously
after config parse, and can be added/edited at runtime from the UI, so a
one-shot pass at import time is not enough. A daemon thread re-syncs on a short
interval; each pass is idempotent and only writes when a value actually changes.

Registered in config.yaml as::

    litellm_settings:
      callbacks: ["litellm_savings_pricing_fix.instance"]
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any

import litellm
from litellm._logging import verbose_proxy_logger
from litellm.integrations.custom_logger import CustomLogger

# Pricing fields that savings/caching math reads. Copied verbatim when present.
_PRICING_FIELDS = (
    "input_cost_per_token",
    "output_cost_per_token",
    "cache_read_input_token_cost",
    "cache_creation_input_token_cost",
)

_SYNC_INTERVAL_SECONDS = float(os.getenv("SAVINGS_PRICING_SYNC_INTERVAL", "30"))


def _deployment_pricing(model_id: str | None) -> dict[str, Any]:
    """Pricing that Router stored under the deployment's UUID key (never stripped)."""
    if not model_id:
        return {}
    entry = litellm.model_cost.get(model_id) or {}
    if not isinstance(entry, dict):
        return {}
    return {f: entry[f] for f in _PRICING_FIELDS if entry.get(f) is not None}


def _pricing_from_litellm_params(params: Any) -> dict[str, Any]:
    """Pricing set directly on litellm_params (config-style custom pricing)."""
    out: dict[str, Any] = {}
    for f in _PRICING_FIELDS:
        try:
            v = params.get(f) if hasattr(params, "get") else getattr(params, f, None)
        except Exception:  # noqa: BLE001 - defensive: params shape varies by version
            v = None
        if v is not None:
            out[f] = v
    return out


def _lookup_is_correct(public_name: str, dep: dict[str, Any], pricing: dict[str, Any]) -> bool:
    """True when the savings code's own lookup already returns the right input cost.

    Mirrors ``_input_and_cache_read_cost`` exactly (same helper, same arguments the
    spend writer passes) so a pass is skipped only when the real thing works.
    """
    expected = pricing.get("input_cost_per_token")
    if expected is None:
        return False
    lp = dep.get("litellm_params") or {}
    try:
        provider = lp.get("custom_llm_provider") if hasattr(lp, "get") else None
    except Exception:  # noqa: BLE001
        provider = None
    try:
        from litellm.proxy.spend_tracking.savings import _input_and_cache_read_cost

        input_cost, _ = _input_and_cache_read_cost(public_name, provider)
    except Exception:  # noqa: BLE001
        return False
    return input_cost == expected


def sync_public_model_pricing() -> int:
    """Copy deployment pricing onto public model_name keys. Returns #models updated."""
    try:
        from litellm.proxy.proxy_server import llm_router
    except Exception as e:  # noqa: BLE001 - proxy_server not importable yet
        verbose_proxy_logger.debug("savings-pricing-fix: proxy_server unavailable (%s)", e)
        return 0

    if llm_router is None:
        return 0

    deployments = getattr(llm_router, "model_list", None) or []
    updated = 0

    for dep in deployments:
        if not isinstance(dep, dict):
            continue
        public_name = dep.get("model_name")
        if not public_name:
            continue

        model_info = dep.get("model_info") or {}
        model_id = model_info.get("id") if isinstance(model_info, dict) else None

        pricing = _deployment_pricing(model_id)
        if not pricing:
            pricing = _pricing_from_litellm_params(dep.get("litellm_params") or {})
        if not pricing:
            # No custom pricing on this deployment -> nothing to mirror. Never guess.
            continue

        # "Already correct" must be judged by the EFFECTIVE lookup the savings code
        # performs, not by the public key alone -- an unpriced provider-prefixed key
        # shadows a priced bare key, so checking only the bare key would let the
        # broken state look done and skip the repair.
        if _lookup_is_correct(public_name, dep, pricing):
            continue  # already correct; keep this pass a no-op

        payload = dict(pricing)
        # register_model() warns when cache fields are absent; mirror input cost so
        # prompt-caching savings compute as 0 rather than emitting a bogus discount.
        payload.setdefault("cache_read_input_token_cost", payload.get("input_cost_per_token"))

        provider = None
        lp = dep.get("litellm_params") or {}
        try:
            provider = lp.get("custom_llm_provider") if hasattr(lp, "get") else None
        except Exception:  # noqa: BLE001
            provider = None
        if provider:
            payload.setdefault("litellm_provider", provider)
        payload.setdefault("mode", "chat")

        # Register the public name AND every provider-prefixed variant of it.
        #
        # This second part is essential: get_model_info() resolves
        # ("muse-glimmer-30b", "openai") by preferring the combined key
        # "openai/muse-glimmer-30b". Router already created that key via
        # shared_backend_model_info(), which stripped the pricing out of it, so a
        # priced bare "muse-glimmer-30b" entry alone stays shadowed by the
        # unpriced prefixed one and the lookup still yields 0.0. Verified against
        # the live proxy: pricing the bare key only -> (0.0, 0.0); pricing both
        # -> (3.5e-07, 3.5e-07).
        targets = {public_name: payload}
        backend_model = None
        try:
            backend_model = lp.get("model") if hasattr(lp, "get") else None
        except Exception:  # noqa: BLE001
            backend_model = None
        for prov in {provider, litellm.model_cost.get(public_name, {}).get("litellm_provider")}:
            if not prov:
                continue
            if not public_name.startswith(f"{prov}/"):
                targets[f"{prov}/{public_name}"] = payload
            if backend_model and not str(backend_model).startswith(f"{prov}/"):
                targets[f"{prov}/{backend_model}"] = payload
        if backend_model and backend_model != public_name:
            targets[str(backend_model)] = payload

        try:
            litellm.register_model(model_cost=targets)
            updated += 1
            verbose_proxy_logger.info(
                "savings-pricing-fix: registered pricing for %r under keys %s (input_cost_per_token=%s)",
                public_name,
                sorted(targets),
                payload.get("input_cost_per_token"),
            )
        except Exception as e:  # noqa: BLE001 - never break the proxy over a cost-map write
            verbose_proxy_logger.warning(
                "savings-pricing-fix: failed to register %r: %s", public_name, e
            )

    return updated


class SavingsPricingFix(CustomLogger):
    """Keeps public-model-name pricing in sync so savings dollars are non-zero."""

    def __init__(self) -> None:
        super().__init__()
        self._stop = threading.Event()
        sync_public_model_pricing()  # best effort now; router may not be up yet
        self._thread = threading.Thread(
            target=self._loop, name="savings-pricing-fix", daemon=True
        )
        self._thread.start()
        verbose_proxy_logger.info(
            "savings-pricing-fix: active (sync interval %ss)", _SYNC_INTERVAL_SECONDS
        )

    def _loop(self) -> None:
        while not self._stop.wait(_SYNC_INTERVAL_SECONDS):
            try:
                sync_public_model_pricing()
            except Exception as e:  # noqa: BLE001 - background thread must never die
                verbose_proxy_logger.warning("savings-pricing-fix: sync error: %s", e)


instance = SavingsPricingFix()
