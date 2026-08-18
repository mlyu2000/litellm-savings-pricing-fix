import json, asyncio
from prisma import Prisma

async def main():
    db = Prisma()
    await db.connect()
    rows = await db.query_raw('''
        SELECT model_name, litellm_params, model_info
        FROM "LiteLLM_ProxyModelTable"
    ''')
    for r in rows:
        lp = r["litellm_params"]
        mi = r["model_info"]
        if isinstance(lp, str): lp = json.loads(lp)
        if isinstance(mi, str): mi = json.loads(mi)
        print("### model_name:", r["model_name"])
        print("  litellm_params.model     :", lp.get("model"))
        print("  litellm_params.provider  :", lp.get("custom_llm_provider"))
        print("  model_info.base_model    :", mi.get("base_model"))
        print("  model_info.input_cost    :", mi.get("input_cost_per_token"))
        print("  model_info.output_cost   :", mi.get("output_cost_per_token"))
        print("  model_info.id            :", mi.get("id"))
        print()
    await db.disconnect()

asyncio.run(main())
