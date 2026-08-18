import litellm
from litellm.proxy.spend_tracking.savings import _input_and_cache_read_cost

PRICE = {"input_cost_per_token": 3.5e-07, "output_cost_per_token": 1.5e-06,
         "cache_read_input_token_cost": 3.5e-07, "litellm_provider": "openai", "mode": "chat"}

print("--- case A: only PUBLIC name registered, provider key absent ---")
litellm.model_cost.pop("openai/muse-a", None)
litellm.register_model(model_cost={"muse-a": dict(PRICE)})
print("  lookup('muse-a','openai') =", _input_and_cache_read_cost("muse-a", "openai"))

print("--- case B: PUBLIC name priced AND provider-prefixed key exists but UNPRICED ---")
litellm.register_model(model_cost={"muse-b": dict(PRICE)})
litellm.model_cost["openai/muse-b"] = {"litellm_provider": "openai", "mode": "chat"}
print("  model_cost['muse-b'].input =", litellm.model_cost["muse-b"].get("input_cost_per_token"))
print("  model_cost['openai/muse-b'].input =", litellm.model_cost["openai/muse-b"].get("input_cost_per_token"))
print("  lookup('muse-b','openai') =", _input_and_cache_read_cost("muse-b", "openai"))

print("--- case C: fix BOTH keys ---")
litellm.register_model(model_cost={"muse-b": dict(PRICE), "openai/muse-b": dict(PRICE)})
print("  lookup('muse-b','openai') =", _input_and_cache_read_cost("muse-b", "openai"))
