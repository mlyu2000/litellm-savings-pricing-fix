# [Bug]: Compression/caching savings always $0.00 for any custom (non-cost-map) model, even with a single deployment

## Check for existing issues

- [x] I have searched the existing issues and checked that my issue is not a duplicate.

Related: #37117 (same root cause in `savings.py`, but scoped there to *multiple deployments per `model_name` + `cost-based-routing`*). Filing separately because the trigger is much broader — a **single deployment with default routing** is enough — and because there is an additional key-shadowing behaviour that constrains the fix. Also related: #35693 (same `shared_backend_model_info()` stripping, surfaced as an unsuppressible cache-cost warning).

## What happened?

The Cost Optimization dashboard reports **"$0.00" next to a perfectly correct non-zero "N tokens compressed"**. In our case: `2,642,007 tokens compressed`, `compression_savings_spend = $0.00`, while real `spend` for the same rollup row was `$11.71`.

The trigger is not multi-deployment routing. It is simply:

> the deployment carries operator-supplied custom pricing **and** the model is not in LiteLLM's built-in cost map — i.e. **any self-hosted / custom model**.

Chain of events for a single deployment:

1. `Router._create_deployment()` registers the deployment's pricing under **two** keys:
   - the deployment UUID -> full pricing retained
   - `{provider}/{model}` -> passed through `shared_backend_model_info()`, which **strips every pricing field**
2. The **public `model_name`** — the value the spend log records, and therefore the only thing `compute_savings_spend()` receives — is **never registered with pricing at all**.
3. `_input_and_cache_read_cost()` calls `litellm.get_model_info(model=<public name>, custom_llm_provider=...)`, which raises `"This model isn't mapped yet"` for a custom model.
4. That raise is caught and the helper "falls open" to `(0.0, 0.0)`.
5. `compression = saved_tokens * 0.0 == 0.0`.

Billing (`spend`) is unaffected, because response-cost calculation reads the deployment object directly instead of going through `litellm.model_cost`. Only the savings columns break, which is why the token count and the dollar figure disagree.

## Relevant log output

```
get_model_info('muse-glimmer-30b','openai')
  -> Exception: This model isn't mapped yet. model=muse-glimmer-30b, custom_llm_provider=openai

_input_and_cache_read_cost('muse-glimmer-30b','openai') = (0.0, 0.0)
```

DB rollup row (`LiteLLM_DailyUserSpend`) showing the contradiction:

```
date=2026-08-18 model=muse-glimmer-30b custom_llm_provider=openai
  prompt_tokens             = 31,274,060
  spend                     = 11.7122      <-- billing works
  compression_saved_tokens  =  2,642,007   <-- correct
  compression_savings_spend =  0.0         <-- should be ~$0.9247
  api_requests              =  2,287
```

The per-request guardrail metadata is recorded correctly, so nothing is wrong upstream of pricing:

```json
{"guardrail_name": "headroom-compression", "guardrail_provider": "headroom",
 "guardrail_status": "success",
 "guardrail_response": {"tokens_before": 49323, "tokens_after": 49206, "tokens_saved": 117}}
```

## Steps to Reproduce

Minimal config — **one** deployment, no `router_settings`, no `cost-based-routing`:

```yaml
model_list:
  - model_name: muse-glimmer-30b
    litellm_params:
      model: muse-glimmer-30b
      custom_llm_provider: openai
      api_base: https://your-self-hosted-endpoint/v1
      api_key: os.environ/MY_TOKEN
      input_cost_per_token: 3.5e-07
      output_cost_per_token: 1.5e-06

guardrails:
  - guardrail_name: headroom-compression
    litellm_params:
      guardrail: headroom
      mode: pre_call
      api_base: http://headroom-proxy:8787
      default_on: true
```

Send traffic through it, then read `/user/daily/activity` (or the Cost Optimization tile): `total_compression_saved_tokens` climbs, `total_compression_savings_spend` stays `0.0`.

Reproduced directly in the running container, replaying what `Router` does for that single deployment:

```python
import litellm
from litellm.router import shared_backend_model_info
from litellm.proxy.spend_tracking.savings import _input_and_cache_read_cost

PRICE = {"input_cost_per_token": 3.5e-07, "output_cost_per_token": 1.5e-06,
         "cache_read_input_token_cost": 3.5e-07}

full = dict(PRICE, id="dep-solo")
litellm.register_model(model_cost={"dep-solo": full})
litellm.register_model(model_cost={"openai/solo-model": shared_backend_model_info(full)})

print(litellm.model_cost["dep-solo"]["input_cost_per_token"])          # 3.5e-07
print(litellm.model_cost["openai/solo-model"]["input_cost_per_token"]) # None
print(litellm.model_cost.get("solo-model"))                           # None
print(_input_and_cache_read_cost("solo-model", "openai"))              # (0.0, 0.0)
```

Output:

```
model_cost['dep-solo'].input           = 3.5e-07
model_cost['openai/solo-model'].input  = None
model_cost['solo-model']               = None
LOOKUP('solo-model','openai')          = (0.0, 0.0)
```

### Second finding: the provider-prefixed key shadows the public name

Important for whichever fix is chosen. `get_model_info()` prefers the combined `{provider}/{model}` key, and `Router` has already created that key *without* pricing. So registering pricing under the bare public name is **not** sufficient:

```
after pricing bare 'solo-model':
  model_cost['solo-model'].input        = 3.5e-07
  model_cost['openai/solo-model'].input = None
  LOOKUP('solo-model','openai')         = (0.0, 0.0)   <-- STILL ZERO

after also pricing 'openai/solo-model':
  LOOKUP('solo-model','openai')         = (3.5e-07, 3.5e-07)   <-- fixed
```

## What did you expect to happen?

`compression_savings_spend` / `prompt_caching_savings_spend` should price saved tokens at the deployment's configured input rate whenever that rate is known — which it demonstrably is, since ordinary `spend` is calculated correctly from the same deployment. Expected for the row above: `2,642,007 x 3.5e-07 = $0.9247`.

At minimum, savings should never silently render `$0.00` beside a non-zero token count; that reads as "compression achieved nothing" rather than "pricing lookup failed".

## Suggested fix

Preferred: make the savings path deployment-aware rather than name-aware, so key shadowing is irrelevant.

**Option C** (in addition to Options A/B in #37117): have `_input_and_cache_read_cost()` consult `Router.get_deployment_model_info(model_id, model)` before falling back to `get_model_info()`. `savings.py` already imports `Router` for the autorouter baseline and `_effective_model_info()` already performs deployment-aware resolution, so most of the plumbing exists.

Two smaller points regardless of approach:

1. Any cost-map-repair fix must also write the `{provider}/{model}` key, or stop `shared_backend_model_info()` from stripping pricing when a single deployment owns that key (cf. #35693).
2. Consider distinguishing "priced at zero" from "price unknown". The current fall-open to `(0.0, 0.0)` turns a lookup failure into a confident `$0.00`; a debug log exists but nothing surfaces to the operator.

`compression_savings_spend` is written with `increment`, so historical rows will remain `$0.00` after a fix and need a separate backfill.

## Workaround

A `CustomLogger` registered via `litellm_settings.callbacks` that mirrors each deployment's pricing (read back from `litellm.model_cost[<deployment id>]`) onto both the public `model_name` and the `{provider}/{model}` key, re-synced on an interval to catch DB/UI-added deployments. It invents no prices: deployments without custom pricing are skipped, so nothing is over-reported.

Verified end-to-end against the live proxy after deploying it:

```
delta saved_tokens = 734
delta saved_usd    = 0.000256900
expected (734 x 3.5e-07) = 0.000256900   MATCH

/user/daily/activity -> total_compression_savings_spend = 0.00113715   (was 0.0)
```

Also confirmed to survive a pod restart (860 saved tokens -> $0.000301, exact match).

## Are you a ML Ops Team?

Yes

## What LiteLLM version are you on?

v1.96.2 (also verified present in v1.97.0)

## Twitter / LinkedIn details

_No response_
