import asyncio

import pytest
from test_context_disclosure import GatewayStub, SocketStub, wait_for
from test_program import queued

from niero.models import PodFeedback
from niero.neuro import NeuroSession


def notices(socket):
    return [
        message['data']['message'] for message in socket.messages
        if message['command'] == 'context'
        and message['data']['message'] in (
            'Laser activated.', 'Pod program did not activate: not_ready.'
        )
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize('status', ['activated', 'rejected'])
@pytest.mark.parametrize('fail_notice', [True, False])
async def test_program_notice_retries_only_if_its_send_failed(status, fail_notice):
    controller, snapshot = queued()
    snapshot.pod_feedback = PodFeedback(
        program_nonce=1, program_status=status, program_reason='not_ready'
    )
    session = NeuroSession(GatewayStub(snapshot), 'unused', force_interval=0)
    session.controller = controller
    session.connected = True
    failing = SocketStub(fail_context=fail_notice, fail_combat=not fail_notice)
    with pytest.raises(ConnectionError, match='simulated context send failure'):
        await session.tick(failing)
    assert not controller.program_pending
    assert controller.control(snapshot, True).program_nonce == 0
    await session.release()
    session.context.reset_connection()
    session.connected = True
    socket = SocketStub()
    ticker = asyncio.create_task(session.tick(socket))
    try:
        await wait_for(lambda: any(
            message['command'] == 'context' and 'Pod order:' in message['data']['message']
            for message in socket.messages
        ))
        assert len(notices(socket)) == int(fail_notice)
        assert controller.order.strategy == 'hold' and not controller.owned
        assert controller.control(snapshot, True).program_nonce == 0
        await asyncio.sleep(.15)
        assert len(notices(socket)) == int(fail_notice)
    finally:
        ticker.cancel()
        await asyncio.gather(ticker, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize('new_game_session', [False, True])
async def test_program_notice_waits_for_fresh_state_and_discards_old_game(new_game_session):
    controller, snapshot = queued()
    snapshot.pod_feedback = PodFeedback(program_nonce=1, program_status='activated')
    gateway = GatewayStub(snapshot)
    session = NeuroSession(gateway, 'unused', force_interval=0)
    session.controller = controller
    session.connected = True
    with pytest.raises(ConnectionError):
        await session.tick(SocketStub(fail_context=True))
    await session.release()
    gateway.fresh = None
    socket = SocketStub()
    session.connected = True
    ticker = asyncio.create_task(session.tick(socket))
    try:
        await asyncio.sleep(.15)
        assert not notices(socket)
        if new_game_session:
            snapshot = snapshot.model_copy(update={
                'session': 'another-game', 'pod_feedback': PodFeedback(),
            })
        gateway.fresh = snapshot
        await wait_for(lambda: any(
            message['command'] == 'context' and 'Pod order:' in message['data']['message']
            for message in socket.messages
        ))
        assert len(notices(socket)) == int(not new_game_session)
        assert not controller.owned
        assert controller.control(snapshot, True).program_nonce == 0
    finally:
        ticker.cancel()
        await asyncio.gather(ticker, return_exceptions=True)
