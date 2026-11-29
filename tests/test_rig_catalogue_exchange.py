import json
import os
import sys
from pathlib import Path
from uuid import uuid4

import asyncpg
import pgserver
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agents/rig"))
if not (ROOT / "agents/_chassis").is_dir():  # run in place: Tank arrives at run time
    sys.path.insert(0, str(Path(os.environ["TANK_SOURCE_DIR"]) / "agents/_chassis"))

from rigbox.exchange import mutate, page
from rigbox.service import RigError, Service
from rigbox.store import PgStore

FIXTURE = Path(__file__).parent / "fixtures/rig-exchange/record.json"


@pytest.mark.asyncio
async def test_native_catalogue_import_replay_undo(tmp_path):
    server = pgserver.get_server(tmp_path / "db")
    pool = await asyncpg.create_pool(server.get_uri(),min_size=1,max_size=3)
    service = Service(PgStore(pool))
    await service.store.apply_schema()
    async with service.store.pool.acquire() as conn:
        assert not await conn.fetchval("SELECT to_regclass('agent_rig.catalogue_exchange') IS NOT NULL")
        await conn.execute("CREATE SCHEMA tank; CREATE TABLE tank.command_threads(tenant_id uuid); ALTER TABLE tank.command_threads ENABLE ROW LEVEL SECURITY")
    tenant = str(uuid4())
    values = json.loads(FIXTURE.read_text())
    first = {"import_id":str(uuid4()),"row_number":1,"values":values}
    ident = (await mutate(service,tenant,first))["id"]
    assert (await mutate(service,tenant,first))["id"] == ident
    rows = (await page(service.store,tenant,None))["records"]
    assert [r["sku"] for r in rows] == [ident]
    second = {**first,"import_id":str(uuid4()),"record_id":ident,"values":{**values,"name":values["brand"]}}
    await mutate(service,tenant,second)
    undo = {**second,"values":None,"undo":True}
    with pytest.raises(RigError):
        await mutate(service,str(uuid4()),undo)
    await mutate(service,tenant,undo)
    assert (await page(service.store,tenant,None))["records"] == rows
    await mutate(service,tenant,{**first,"record_id":ident,"values":None,"undo":True})
    assert (await page(service.store,tenant,None))["records"] == []
    await pool.close()
