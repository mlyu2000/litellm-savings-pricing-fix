import json, asyncio
from prisma import Prisma

async def main():
    db = Prisma()
    await db.connect()

    print("=== raw DailyUserSpend rows with saved tokens > 0 ===")
    rows = await db.query_raw('''
        SELECT date, model, custom_llm_provider, api_key,
               prompt_tokens, spend,
               compression_saved_tokens, compression_savings_spend,
               prompt_caching_savings_spend, api_requests, updated_at::text AS upd
        FROM "LiteLLM_DailyUserSpend"
        WHERE compression_saved_tokens > 0
        ORDER BY compression_saved_tokens DESC LIMIT 20
    ''')
    for r in rows:
        print(r)

    print("\n=== how many spendlogs have tokens_saved>0, and what model/provider ===")
    rows = await db.query_raw('''
        SELECT model, custom_llm_provider, COUNT(*) AS n, SUM(spend) AS spend
        FROM "LiteLLM_SpendLogs"
        WHERE metadata::text LIKE '%"tokens_saved"%'
        GROUP BY model, custom_llm_provider
        ORDER BY n DESC LIMIT 20
    ''')
    for r in rows:
        print(r)

    print("\n=== one spendlog that really saved tokens ===")
    rows = await db.query_raw('''
        SELECT "startTime"::text AS st, model, custom_llm_provider, spend, metadata
        FROM "LiteLLM_SpendLogs"
        WHERE metadata::text LIKE '%"tokens_saved"%'
          AND metadata::text NOT LIKE '%"tokens_saved": 0%'
        ORDER BY "startTime" DESC LIMIT 2
    ''')
    for r in rows:
        md = r.get("metadata")
        if isinstance(md, str):
            try: md = json.loads(md)
            except Exception: pass
        print("st=", r.get("st"), "model=", r.get("model"),
              "provider=", r.get("custom_llm_provider"), "spend=", r.get("spend"))
        if isinstance(md, dict):
            print("  guardrail_information:", json.dumps(md.get("guardrail_information"))[:600])
        print()
    await db.disconnect()

asyncio.run(main())
