import asyncio, json
from prisma import Prisma

async def main():
    db = Prisma()
    await db.connect()
    rows = await db.query_raw('''
        SELECT "startTime"::text AS st, model, custom_llm_provider, spend, metadata
        FROM "LiteLLM_SpendLogs"
        ORDER BY "startTime" DESC LIMIT 8
    ''')
    for r in rows:
        md = r.get("metadata")
        if isinstance(md, str):
            try: md = json.loads(md)
            except Exception: md = {}
        gi = (md or {}).get("guardrail_information")
        saved = None
        if isinstance(gi, list):
            for e in gi:
                if isinstance(e, dict) and e.get("guardrail_provider") == "headroom":
                    gr = e.get("guardrail_response") or {}
                    saved = gr.get("tokens_saved")
                    before = gr.get("tokens_before")
                    after = gr.get("tokens_after")
                    print(f'{r["st"]} model={r["model"]} prov={r["custom_llm_provider"]!r} '
                          f'saved={saved} before={before} after={after} '
                          f'expected_usd={ (saved or 0) * 3.5e-07 :.9f}')
                    break
        if saved is None:
            print(f'{r["st"]} model={r["model"]} prov={r["custom_llm_provider"]!r} no-headroom-entry')
    await db.disconnect()

asyncio.run(main())
