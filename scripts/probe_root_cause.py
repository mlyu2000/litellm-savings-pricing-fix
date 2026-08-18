"""End-to-end proof of the $0.00 compression-savings bug on CS1 litellm.

Reproduces exactly what the proxy does at startup for the muse-glimmer-30b
deployment, then does the savings lookup the spend writer does.
"""
import litellm
from litellm.router import shared_backend_model_info
from litellm.proxy.spend_tracking.savings import (
    _input_and_cache_read_cost,
    compute_savings_spend,
)

DEPLOYMENT_ID = "91125a32-e0b0-427d-99e5-4b0c69880bf6"
PUBLIC_NAME = "muse-glimmer-30b"
BACKEND_MODEL = "muse-glimmer-30b"
PROVIDER = "openai"
INPUT_COST = 3.5e-07

# ---- What Router._create_deployment() does ----------------------------------
model_info_dict = {
    "id": DEPLOYMENT_ID,
    "input_cost_per_token": INPUT_COST,
    "output_cost_per_token": 1.5e-06,
    "cache_read_input_token_cost": INPUT_COST,
}

# 1) full pricing under the DEPLOYMENT ID key
litellm.register_model(model_cost={DEPLOYMENT_ID: model_info_dict})

# 2) pricing-STRIPPED info under the shared "{provider}/{model}" key
shared_name = f"{PROVIDER}/{BACKEND_MODEL}"
shared = shared_backend_model_info(model_info_dict)
print("what lands on the shared key", shared_name, "->", shared)
litellm.register_model(model_cost={shared_name: shared})

print()
print("litellm.model_cost['%s'].input_cost_per_token = %r"
      % (DEPLOYMENT_ID, litellm.model_cost[DEPLOYMENT_ID].get("input_cost_per_token")))
print("litellm.model_cost['%s'].input_cost_per_token = %r"
      % (shared_name, litellm.model_cost.get(shared_name, {}).get("input_cost_per_token")))

# ---- What db_spend_update_writer does for the savings tile ------------------
# payload["model"] is the PUBLIC name, payload["custom_llm_provider"] the provider.
print()
print("spend-writer lookup: _input_and_cache_read_cost(%r, %r) = %r"
      % (PUBLIC_NAME, PROVIDER, _input_and_cache_read_cost(PUBLIC_NAME, PROVIDER)))

SAVED = 2642007
s = compute_savings_spend(PUBLIC_NAME, PROVIDER, SAVED, 0)
print("compute_savings_spend(saved=%d) -> compression=%r" % (SAVED, s.compression))
print("what the tile SHOULD show      -> %.6f" % (SAVED * INPUT_COST))
