"""Prove the single-deployment trigger and the key-shadowing detail.

Distinguishes this report from #37117, which frames the bug as specific to
multiple deployments per model_name + cost-based-routing.
"""
import litellm
from litellm.router import shared_backend_model_info
from litellm.proxy.spend_tracking.savings import _input_and_cache_read_cost

PRICE = {"input_cost_per_token": 3.5e-07, "output_cost_per_token": 1.5e-06,
         "cache_read_input_token_cost": 3.5e-07}

print("=" * 72)
print("A) SINGLE deployment, default routing -> savings still price at $0")
print("=" * 72)
# exactly what Router does for ONE deployment: public name 'solo-model',
# litellm_params.model 'solo-model', custom_llm_provider 'openai'
full = dict(PRICE, id="dep-solo")
litellm.register_model(model_cost={"dep-solo": full})
litellm.register_model(model_cost={"openai/solo-model": shared_backend_model_info(full)})

print("  model_cost['dep-solo'].input           =",
      litellm.model_cost["dep-solo"].get("input_cost_per_token"))
print("  model_cost['openai/solo-model'].input  =",
      litellm.model_cost["openai/solo-model"].get("input_cost_per_token"))
print("  model_cost['solo-model']                =",
      litellm.model_cost.get("solo-model"))
print("  LOOKUP('solo-model','openai')           =",
      _input_and_cache_read_cost("solo-model", "openai"))
print("  -> only ONE deployment involved, no cost-based-routing configured.")

print()
print("=" * 72)
print("B) Pricing the PUBLIC name alone is NOT enough (key shadowing)")
print("=" * 72)
litellm.register_model(model_cost={"solo-model": dict(PRICE)})
print("  after pricing bare 'solo-model':")
print("    model_cost['solo-model'].input        =",
      litellm.model_cost["solo-model"].get("input_cost_per_token"))
print("    model_cost['openai/solo-model'].input =",
      litellm.model_cost["openai/solo-model"].get("input_cost_per_token"))
print("    LOOKUP('solo-model','openai')         =",
      _input_and_cache_read_cost("solo-model", "openai"),
      "  <-- STILL ZERO: prefixed key wins")

print()
print("  now price the provider-prefixed key too:")
litellm.register_model(model_cost={"openai/solo-model": dict(PRICE)})
print("    LOOKUP('solo-model','openai')         =",
      _input_and_cache_read_cost("solo-model", "openai"), "  <-- fixed")
