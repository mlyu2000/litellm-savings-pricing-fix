Confirming this on **v1.96.2** and **v1.97.0**, with two additions that widen the scope of the report and affect the fix.

### 1. It is not limited to multi-deployment or `cost-based-routing`

We hit identical `$0.00` savings with **one single deployment**, default routing, no `router_settings` at all:

```yaml
model_list:
  - model_name: muse-glimmer-30b
    litellm_params:
      model: muse-glimmer-30b
      custom_llm_provider: openai
      api_base: https://.../v1
      input_cost_per_token: 3.5e-07
      output_cost_per_token: 1.5e-06
```

Reproduced inside the running proxy container, replaying exactly what `Router._create_deployment()` does for that one deployment:

```
model_cost['dep-solo'].input           = 3.5e-07     # deployment-id key: priced
model_cost['openai/solo-model'].input  = None        # shared key: pricing stripped
model_cost['solo-model']               = None        # PUBLIC name: never registered
LOOKUP('solo-model','openai')          = (0.0, 0.0)
```

So the trigger is simply *"deployment has custom pricing and the model is absent from the built-in cost map"* — i.e. **any self-hosted or custom model**. Multiple deployments and cost-based-routing aren't required, which makes the blast radius much larger than the current title suggests.

Real effect on our dashboard, with a correct token count next to a zero dollar figure:

```
date=2026-08-18 model=muse-glimmer-30b provider=openai
  prompt_tokens             = 31,274,060
  spend                     = 11.7122      <-- real billing is fine
  compression_saved_tokens  =  2,642,007   <-- correct
  compression_savings_spend =  0.0         <-- should be ~$0.92
```

Note `spend` is unaffected because response-cost calculation reads the deployment directly rather than going through `litellm.model_cost`; only the savings path is broken.

### 2. Fixing the public/backend name alone is not sufficient — the prefixed key shadows it

Worth flagging for whichever option you take: `get_model_info()` prefers the combined `{provider}/{model}` key. Because `Router` has *already* created that key via `shared_backend_model_info()` with pricing removed, registering the pricing under the bare name leaves the lookup still returning zero:

```
after pricing bare 'solo-model':
  model_cost['solo-model'].input        = 3.5e-07
  model_cost['openai/solo-model'].input = None
  LOOKUP('solo-model','openai')         = (0.0, 0.0)   <-- STILL ZERO

after also pricing 'openai/solo-model':
  LOOKUP('solo-model','openai')         = (3.5e-07, 3.5e-07)   <-- fixed
```

Any fix that repairs the cost map has to write the provider-prefixed key too (or stop `shared_backend_model_info()` from stripping pricing when only one deployment owns the key). A fix that threads the deployment ID / explicit prices into `compute_savings_spend()` — your Options A and B — sidesteps the shadowing entirely and is the more robust direction, and I'd add a third option:

**Option C:** have `_input_and_cache_read_cost()` consult `Router.get_deployment_model_info(model_id, model)` before falling back to `get_model_info()`. `savings.py` already imports `Router` for the autorouter baseline path and `_effective_model_info()` already does exactly this kind of deployment-aware resolution, so the plumbing largely exists.

### Workaround for anyone blocked

A small `CustomLogger` registered via `litellm_settings.callbacks` that mirrors each deployment's pricing (read back from `litellm.model_cost[<deployment id>]`) onto both the public name and the `{provider}/{model}` key, re-synced periodically to cover DB/UI-added deployments. It invents no prices — deployments without custom pricing are skipped. After deploying it, verified end-to-end on the live proxy:

```
delta saved_tokens = 734
delta saved_usd    = 0.000256900
expected (734 x 3.5e-07) = 0.000256900   MATCH

/user/daily/activity -> total_compression_savings_spend = 0.00113715   (was 0.0)
```

One caveat for the eventual fix: `compression_savings_spend` is written with `increment`, so historical rows stay at `$0.00` and need a separate backfill.
