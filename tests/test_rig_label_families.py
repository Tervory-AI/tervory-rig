"""Rig label families follow the approved database content (moved from Tank's
tests/test_labels1_families.py)."""
import uuid


def test_rig_families_follow_the_approved_database_content():
    import asyncio
    from test_rig_gold import candidates, uploaded
    from rigbox.store import MemoryStore
    async def check():
        store = MemoryStore()
        tenant = str(uuid.uuid4())
        await uploaded(store, tenant)
        rows = await candidates(store, tenant)
        assert rows[0]['label_family'] == rows[1]['label_family']
        assert rows == await candidates(store, tenant)
        await store.upsert_fit(tenant, dict(part_sku='PART-1', fits_sku='BASE-1', rule={'mount': 'new'}, approved=True))
        assert rows[0]['label_family'] != (await candidates(store, tenant))[0]['label_family']
    asyncio.run(check())
