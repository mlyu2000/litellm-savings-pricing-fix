# litellm-savings-pricing-fix

Fix for LiteLLM reporting **`$0.00` "Compression savings"** on the Cost Optimization
dashboard while simultaneously reporting a correct, non-zero **"N tokens compressed"**.

Upstream: [BerriAI/litellm#37284](https://github.com/BerriAI/litellm/issues/37284)
(related: [#37117](https://github.com/BerriAI/litellm/issues/37117),
[#35693](https://github.com/BerriAI/litellm/issues/35693))

Affected versions: verified on **v1.96.2** and **v1.97.0**.

## Symptom

```
Compression savings
$0.00
2,640,558 tokens compressed
```

Real billing (`spend`) is correct at the same time, which is what makes it confusing.

## Root cause

`litellm/proxy/spend_tracking/savings.py` prices saved tokens like this:

```python
input_cost, cache_read_cost = _input_and_cache_read_cost(model, custom_llm_provider)
compression = max(compression_saved_tokens, 0) * input_cost
```

`_input_and_cache_read_cost()` resolves the price with
`litellm.get_model_info(model=<PUBLIC model_name>, ...)`. But `Router._create_deployment()`
registers a deployment's custom pricing under only two keys:

| key | pricing |
|---|---|
| deployment UUID | **kept** (never consulted by the savings path) |
| `{provider}/{model}` | **stripped** by `shared_backend_model_info()` |
| public `model_name` | **never registered** |

For a custom/self-hosted model there is no built-in cost-map entry to fall back on, so
`get_model_info()` raises, the helper "falls open" to `(0.0, 0.0)`, and
`saved_tokens * 0.0 == 0.0`.

Ordinary `spend` is unaffected because response-cost calculation reads the deployment
object directly rather than going through `litellm.model_cost`.

### Two findings worth knowing

1. **A single deployment with default routing is enough.** #37117 frames this as specific
   to multiple deployments per `model_name` + `cost-based-routing`; it is not. The real
   trigger is "custom pricing + model absent from the built-in cost map".
2. **The provider-prefixed key shadows the public name.** `get_model_info()` prefers
   `{provider}/{model}`, and `Router` already created that key *unpriced*. So pricing the
   bare public name alone still yields `(0.0, 0.0)` — both keys must be repaired.

## The fix

`litellm_savings_pricing_fix.py` is a `CustomLogger` that mirrors each deployment's
pricing (read back from `litellm.model_cost[<deployment id>]`, or from `litellm_params`)
onto the public `model_name` **and** the provider-prefixed variants — the keys the savings
path actually looks up.

It **invents no prices**: a deployment with no custom pricing is skipped, so savings are
never over-reported. Each pass is idempotent, judged by re-running the real
`_input_and_cache_read_cost()` lookup rather than by inspecting one key. A daemon thread
re-syncs periodically (`SAVINGS_PRICING_SYNC_INTERVAL`, default 30s) because deployments
load asynchronously from the DB and can be added at runtime from the UI.

## Deploy

```yaml
# config.yaml
litellm_settings:
  callbacks: ["litellm_savings_pricing_fix.instance"]
```

Make the module importable (mount it and put it on `PYTHONPATH`):

```yaml
# Helm values
volumes:
  - name: litellm-savings-fix
    configMap:
      name: litellm-savings-pricing-fix
      defaultMode: 420
volumeMounts:
  - name: litellm-savings-fix
    mountPath: /opt/litellm-ext
    readOnly: true
envVars:
  PYTHONPATH: "/opt/litellm-ext"
```

```bash
kubectl create configmap litellm-savings-pricing-fix \
  --from-file=litellm_savings_pricing_fix.py=litellm_savings_pricing_fix.py
```

## Verification

Run inside the proxy container.

```bash
python scripts/probe_root_cause.py        # demonstrates the bug
python scripts/proof_single_deployment.py # single-deployment + key-shadowing proof
python scripts/test_fix_module.py         # unit-style check of the fix (asserts PASS)
python scripts/check_savings.py           # DB rollup: saved tokens vs saved dollars
python scripts/check_tile_api.py          # the dashboard API the tile reads
```

Measured on a live proxy after deploying, sending real compression-heavy traffic:

```
delta saved_tokens = 734
delta saved_usd    = 0.000256900
expected (734 x 3.5e-07) = 0.000256900   MATCH

/user/daily/activity -> total_compression_savings_spend = 0.00113715   (was 0.0)
```

Survives a pod restart (860 saved tokens -> `$0.000301`, exact match).

## Caveats

- **No backfill.** `compression_savings_spend` is written with `increment`, so rows already
  recorded as `$0.00` stay that way. Historical values need a one-off recompute.
- This is a **workaround**, not the upstream fix. The correct fix makes the savings path
  deployment-aware (see the issue); remove this module once that ships.
- If compression itself is barely working (we measured ~0.2% on some traffic:
  `tokens_before=49323 -> tokens_after=49206`), the corrected dollar figure will still be
  small. `$0.00` can mask that separate problem.
