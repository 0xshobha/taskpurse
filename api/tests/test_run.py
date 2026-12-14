import os
from types import SimpleNamespace

import httpx
import pytest

from taskpurse import main, run
from taskpurse.ledger import Gap


@pytest.mark.skipif(os.getenv("PUBLIC_READS") != "1", reason="public testnet")
async def test_signed_trial():
    async with main.lifespan(main.app):
        data = await run.replay(SimpleNamespace(app=main.app))
    assert data.initial == "1.1000000" and data.after_dispatch == "0.4477270"
    assert data.mint_block == 71739963 and data.sent == "0.6522730"
    if data.finalized_block >= data.mint_block:
        assert data.mint.net_micro == 600000 and data.mint.fee_micro == 52273
    else:
        assert data.mint is None
    async with httpx.AsyncClient(timeout=15) as http:
        tx = (
            (await http.get(run.proof.HORIZON + "/transactions/" + run.BURN))
            .raise_for_status()
            .json()
        )
    for id, signer in [
        (run.DEPOSIT, data.treasury.agent),
        (run.BURN, data.treasury.owner),
    ]:
        with pytest.raises(Gap):
            run.invocation(tx, id, signer, run.dep.CONTRACT, "dispatch")
