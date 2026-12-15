"""Exercise the actual local MCP subprocess using the optional agent group."""

import os
import sys
from pathlib import Path

import pytest

mcp = pytest.importorskip("mcp")
stdio = mcp.StdioServerParameters(
    command=sys.executable,
    args=["-m", "taskpurse_mcp"],
    cwd=Path(__file__).resolve().parents[1],
)


async def test_agent_has_three_bounded_public_reads():
    async with mcp.Client(stdio) as session:
        tools = (await session.list_tools()).tools
        assert {t.name for t in tools} == {
            "taskpurse_check_pool",
            "taskpurse_follow_position",
            "taskpurse_check_transfer",
        }
        for params in (
            {"burn": "bad"},
            {"burn": "recorded", "credit_usdc": "0.0000001"},
            {"burn": "recorded", "recipient": "0x123"},
        ):
            assert (
                await session.call_tool("taskpurse_check_transfer", params)
            ).is_error
        for t in tools:
            assert t.annotations.read_only_hint and not t.annotations.destructive_hint
            assert t.output_schema["properties"]
        for params in (
            {"pool": "other", "start": 1},
            {"pool": "fixed", "start": 1, "count": 9},
            {"pool": "fixed", "start": 4294967294, "count": 2},
            {"pool": "fixed", "start": 0},
        ):
            assert (await session.call_tool("taskpurse_check_pool", params)).is_error
        assert (
            await session.call_tool(
                "taskpurse_follow_position",
                {"pool": "fixed", "start": 1, "count": 1, "follow": 33},
            )
        ).is_error


@pytest.mark.skipif(os.getenv("PUBLIC_READS") != "1", reason="public Stellar reads")
async def test_agent_follows_yieldblox_with_no_web_server_or_payment():
    args = {"pool": "yieldblox", "start": 65943628, "count": 8}
    async with mcp.Client(stdio, read_timeout_seconds=130) as session:
        data = await session.call_tool("taskpurse_check_pool", args)
        assert not data.is_error
        base = data.structured_content
        assert base["cash_delta_usdc"] == "-3.2415980"
        assert base["withdrawals"] == 2 and base["positions"] == 1
        assert len(base["ledgers"]) == 8 and not base["unexplained_transactions"]
        answer = await session.call_tool(
            "taskpurse_follow_position", dict(args, follow=24)
        )
        assert not answer.is_error
        report = answer.structured_content
        assert report["first_repeat_ledger"] == 65943651
        assert report["followup_only"]["same_position"] == "1.0804561"
        assert "/ba4547d02" in report["first_repeat_evidence"]
        assert (
            report["content_sha256"]
            == "0d85fb80661a6676e63d9f0a3a6f238d2bcd77629d64cf5cf2e4e8623a2243dc"
        )


@pytest.mark.skipif(os.getenv("PUBLIC_READS") != "1", reason="public testnet")
async def test_agent_checks_the_published_transfer():
    async with mcp.Client(stdio, read_timeout_seconds=45) as session:
        result = await session.call_tool(
            "taskpurse_check_transfer", {"burn": "recorded"}
        )
        assert not result.is_error
        body = result.structured_content
        assert body["status"] == "confirmed" and body["differences"] == []
        assert body["credit"]["credit_usdc"] == "0.600000"
        assert body["credit"]["block"] == 71739963
        assert body["job"] == "d475a6db-8a1a-5fca-84c0-15360932ef7e"
        assert body["instructions"]["recipient"] == body["credit"]["recipient"]
