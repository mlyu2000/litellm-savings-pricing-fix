"""Test the fix module's sync logic against a realistic router model_list."""
import sys
sys.path.insert(0, "/tmp")

import litellm
from litellm.router import shared_backend_model_info

DEP_ID = "91125a32-e0b0-427d-99e5-4b0c69880bf6"

# --- Reproduce the exact broken startup state -------------------------------
full = {
    "id": DEP_ID,
    "input_cost_per_token": 3.5e-07,
    "output_cost_per_token": 1.5e-06,
    "cache_read_input_token_cost": 3.5e-07,
}
litellm.register_model(model_cost={DEP_ID: full})
litellm.register_model(model_cost={"openai/muse-glimmer-30b": shared_backend_model_info(full)})

from litellm.proxy.spend_tracking.savings import _input_and_cache_read_cost, compute_savings_spend

print("BEFORE fix:")
print("  lookup('muse-glimmer-30b','openai') =", _input_and_cache_read_cost("muse-glimmer-30b", "openai"))
print("  savings USD =", compute_savings_spend("muse-glimmer-30b", "openai", 2642007, 0).compression)

# --- Fake the router the way the proxy exposes it ---------------------------
import litellm.proxy.proxy_server as ps


class FakeRouter:
    model_list = [
        {
            "model_name": "muse-glimmer-30b",
            "litellm_params": {"model": "muse-glimmer-30b", "custom_llm_provider": "openai"},
            "model_info": {"id": DEP_ID},
        },
        # a deployment with NO custom pricing -> must be skipped, not invented
        {
            "model_name": "Qwen/Qwen3.5-4B",
            "litellm_params": {"model": "openai/Qwen/Qwen3.5-4B"},
            "model_info": {"id": "0a46ebeb-35a3-4427-882b-d7cde630fd26"},
        },
    ]


ps.llm_router = FakeRouter()

import litellm_savings_pricing_fix as fix

n = fix.sync_public_model_pricing()
print("\nsync updated:", n, "model(s)")

print("\nAFTER fix:")
print("  lookup('muse-glimmer-30b','openai') =", _input_and_cache_read_cost("muse-glimmer-30b", "openai"))
s = compute_savings_spend("muse-glimmer-30b", "openai", 2642007, 0)
print("  savings USD =", round(s.compression, 6))
print("  expected    =", round(2642007 * 3.5e-07, 6))

print("\nunpriced model must stay unpriced (no invented cost):")
print("  Qwen entry in model_cost:", litellm.model_cost.get("Qwen/Qwen3.5-4B", {}).get("input_cost_per_token"))

print("\nidempotency: second sync should update 0 ->", fix.sync_public_model_pricing())

assert round(s.compression, 6) == round(2642007 * 3.5e-07, 6), "FIX FAILED"
print("\nRESULT: PASS")
