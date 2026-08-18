import asyncio, json, sys
from prisma import Prisma

async def main():
    db = Prisma()
    await db.connect()
    rows = await db.query_raw('''
        SELECT date, model, custom_llm_provider,
               SUM(compression_saved_tokens) AS saved_tok,
               SUM(compression_savings_spend) AS saved_usd,
               SUM(prompt_caching_savings_spend) AS cache_usd,
               SUM(spend) AS spend,
               SUM(api_requests) AS reqs
        FROM "LiteLLM_DailyUserSpend"
        WHERE compression_saved_tokens > 0
        GROUP BY date, model, custom_llm_provider
        ORDER BY date DESC, saved_tok DESC
    ''')
    for r in rows:
        print(json.dumps({k: (float(v) if isinstance(v,(int,float)) else v) for k,v in r.items()}))
    await db.disconnect()

asyncio.run(main())
