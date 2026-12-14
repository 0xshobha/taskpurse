from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from stellar_sdk import Account, StrKey, scval

from taskpurse import testnet as t
from taskpurse.ledger import Gap
from taskpurse.worker import job_key


def profile():
    owner = StrKey.encode_ed25519_public_key(b"o" * 32)
    agent = StrKey.encode_ed25519_public_key(b"a" * 32)
    salt = "11" * 32
    return t.Profile(
        owner=owner,
        agent=agent,
        buyer="0x" + "12" * 20,
        seller="0x" + "13" * 20,
        treasury=t.contract_id(owner, salt),
        salt=salt,
    )


def test_matching_constructor_and_dispatch_terms():
    p = profile()
    now = datetime.now(UTC)
    policy = p.policy(now + timedelta(hours=2), 0)
    tx = t.setup("deploy", p, policy, Account(p.owner, 0), b"local fixture")
    params = tx.transaction.operations[
        0
    ].host_function.create_contract_v2.constructor_args
    terms = scval.to_native(params[0])
    assert not tx.signatures and terms["agent"].address == p.agent
    assert (
        terms["messenger"].address == t.proof.MESSENGER
        and terms["asset"].address == t.proof.ASSET
    )
    assert (
        terms["fee_cap"] == 600000 and terms["per_job"] == terms["allowance"] == 6600000
    )
    assert terms["floor"] == 4000000 and terms["recipient"] == t.proof.word(p.buyer)
    orders = p.orders(
        uuid4(),
        [
            t.Investigation(pool=pool, start=1, end=3, follow=24)
            for pool in ["yieldblox", "fixed"]
        ],
        600000,
    )
    bids = t.bids(orders, 52279, now + timedelta(seconds=120))
    b = t.Book(policy=policy, jobs=[t.Job(bid=bid) for bid in bids])
    b.allocate(now)
    job = orders[0].job
    request = t.dispatch(p, b, job, Account(p.agent, 0), 52279, 0)
    invocation = request.transaction.operations[0].host_function.invoke_contract
    assert not request.signatures and invocation.function_name.sc_symbol == b"dispatch"
    assert [scval.to_native(arg) for arg in invocation.args] == [
        job_key(job),
        1,
        6522790,
        522790,
        True,
    ]
    assert (
        b.free_source == 4477210
        and b.selected(orders[1].job).reason == "Treasury allowance"
    )
    for actor, fee, minimum in [
        (p.owner, 52279, 0),
        (p.agent, 52280, 0),
        (p.agent, 52279, 522791),
    ]:
        with pytest.raises(Gap):
            t.dispatch(p, b, job, Account(actor, 0), fee, minimum)
    with pytest.raises(Gap):
        t.dispatch(p, b, orders[1].job, Account(p.agent, 0), 52279, 0)
    b.control("pause")
    with pytest.raises(ValueError):
        t.dispatch(p, b, job, Account(p.agent, 0), 52279, 0)


def test_network_and_budget_are_immutable():
    p = profile()
    with pytest.raises(ValueError):
        t.Profile.model_validate({**p.model_dump(), "salt": "ff" * 32})
    with pytest.raises(Gap):
        t.mandate(
            p,
            p.policy(datetime.now(UTC) + timedelta(hours=2), 0).model_copy(
                update={"floor_units": 0}
            ),
        )
    assert t.USDC.contract_id(t.Network.PUBLIC_NETWORK_PASSPHRASE) != t.proof.ASSET


def test_readback_fails_closed_on_pause_allowance_or_wrong_cash(monkeypatch):
    pr = profile()
    p = pr.policy(datetime.now(UTC) + timedelta(hours=2), 0)
    state = {
        "mandate": t.mandate(pr, p),
        "spent": scval.to_int128(6500000),
        "version": scval.to_uint32(1),
        "paused": scval.to_bool(False),
        "revoked": scval.to_bool(False),
    }
    values = {"balance": 4500000, "allowance": 0}

    def get(address, contract, name, args):
        assert address == pr.agent
        if name == "state":
            assert not args and contract == pr.treasury
            return scval.to_struct(state)
        assert (
            contract == t.proof.ASSET
            and scval.from_address(args[0]).address == pr.treasury
        )
        if name == "allowance":
            assert scval.from_address(args[1]).address == t.proof.MESSENGER
        return scval.to_int128(values[name])

    monkeypatch.setattr(t, "read_value", get)

    def check():
        t.verify_state(pr, p, spent=6500000, funded=True)

    check()
    for key, new in [("allowance", 1), ("balance", 4499999)]:
        old = values[key]
        values[key] = new
        with pytest.raises(Gap):
            check()
        values[key] = old
    for key, new in [
        ("version", scval.to_uint32(2)),
        ("paused", scval.to_bool(True)),
        ("revoked", scval.to_bool(True)),
        ("spent", scval.to_int128(0)),
    ]:
        old = state[key]
        state[key] = new
        with pytest.raises(Gap):
            check()
        state[key] = old
