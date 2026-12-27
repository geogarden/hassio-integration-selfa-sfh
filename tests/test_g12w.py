from datetime import datetime
from unittest.mock import AsyncMock

import pytest

from custom_components.selfa_sfh.controls import BY_KEY
from custom_components.selfa_sfh.g12w import sync_mode, target


def test_calendar():
    for s in ('2026-12-18T21:59','2026-12-27T22:00','2026-12-28T00:00','2027-01-03T22:00'):
        assert target(datetime.fromisoformat(s)) == 'tou'
    for s in ('2026-12-18T22:00','2026-12-19T13:00','2026-12-27T21:59','2026-12-23T22:00','2026-12-24T15:00','2026-04-06T09:00','2026-06-04T10:00','2026-12-31T22:00'):
        assert target(datetime.fromisoformat(s)) == 'general'


@pytest.mark.asyncio
async def test_mode_changes():
    mode=BY_KEY['operating_mode']
    for raw,desired,expected in [(258,'general',None),(257,'tou',1024),(1024,'general',257),(257,'general',None),(259,'general',None),(512,'tou',None),(65535,'general',None),(769,'general',None)]:
        client=AsyncMock()
        client.read_registers.return_value=[raw]
        client.write_and_confirm.return_value=expected
        await sync_mode(client,mode,desired,lambda:True)
        if expected:
            client.write_and_confirm.assert_awaited_once_with(50000,expected)
        else:
            client.write_and_confirm.assert_not_awaited()
    client.read_registers.return_value=[257]
    await sync_mode(client,mode,'tou',lambda:False)
    client.write_and_confirm.assert_not_awaited()
    try:
        await sync_mode(client,mode,'tou',lambda:True)
    except ValueError:
        return
    raise AssertionError('missing mismatch')
