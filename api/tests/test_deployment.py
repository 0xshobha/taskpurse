import os

import httpx
import pytest

from taskpurse import deployment as d
from taskpurse.ledger import Gap


@pytest.mark.skipif(os.environ.get("PUBLIC_READS") != "1", reason="public testnet")
async def test_deployment_against_live_wasm():
    async with httpx.AsyncClient(timeout=15) as h:
        data = (
            (await h.get(d.HORIZON + "/transactions/" + d.DEPLOY))
            .raise_for_status()
            .json()
        )
    with pytest.raises(Gap):
        d.inspect({**data, "hash": "0" * 64})
    with pytest.raises(Gap):
        d.inspect({**data, "successful": False})
    info = d.inspect(data)
    assert (
        info.ledger == 6249083
        and info.cap == "0.6600000"
        and info.protected_floor == "0.4000000"
    )
    assert (
        info.messenger_allowance == "0.0000000"
        and int(info.spent.replace(".", "")) <= 6600000
    )
