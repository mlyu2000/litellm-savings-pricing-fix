import asyncio, json
from prisma import Prisma

async def main():
    db = Prisma()
    await db.connect()
    rows = await db.query_raw('''
        SELECT SUM(compression_saved_tokens) AS saved_tok,
               SUM(compression_savings_spend) AS saved_usd
        FROM "LiteLLM_DailyUserSpend"
        WHERE model = 'muse-glimmer-30b' AND custom_llm_provider = 'openai'
    ''')
    r = rows[0]
    print(json.dumps({"saved_tok": float(r["saved_tok"] or 0),
                      "saved_usd": float(r["saved_usd"] or 0)}))
    await db.disconnect()

asyncio.run(main())
