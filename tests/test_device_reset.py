# Tests for bidirectional device deregistration and remote factory-reset signaling.
import db
from tests.conftest import (TEST_MAC, device_headers, device_token,
                            register_device, setup_playlist_device)


def test_deregister_requires_mac_and_valid_token(client):
    assert client.post('/api/deregister').status_code == 400
    assert client.post('/api/deregister', headers={'X-Device-Mac': TEST_MAC}).status_code == 403
    assert client.post('/api/deregister', headers={
        'X-Device-Mac': TEST_MAC,
        'X-Device-Token': 'deadbeef' * 4,
    }).status_code == 403


def test_deregister_removes_device_and_clears_state(logged_in):
    pid, _, tok = setup_playlist_device(logged_in, mac=TEST_MAC)
    db.record_battery(TEST_MAC, 88)
    with db.state_lock:
        st = db.load_state()
        st.setdefault('last_seen', {})[TEST_MAC] = 12345
        st.setdefault('device_ips', {})[TEST_MAC] = '192.168.1.50'
        st['queued_image'] = {'base': 'photo', 'source': TEST_MAC}
        db.save_state(st)

    r = logged_in.post('/api/deregister', headers=device_headers(TEST_MAC, tok))
    assert r.status_code == 200
    assert r.get_json() == {'ok': True, 'removed': True}

    assert db.get_device_owner_id(TEST_MAC) is None
    assert db.get_device_playlist_id(TEST_MAC) is None
    assert db.get_playlist_resolution(pid) is None
    assert db.get_battery_history(TEST_MAC) == []
    st2 = db.load_state()
    assert TEST_MAC not in st2.get('last_seen', {})
    assert TEST_MAC not in st2.get('device_ips', {})
    assert st2.get('queued_image') is None

    # Idempotent repeat call
    r2 = logged_in.post('/api/deregister', headers=device_headers(TEST_MAC, tok))
    assert r2.status_code == 200
    assert r2.get_json() == {'ok': True, 'removed': False}


def test_admin_device_delete_queues_reset_and_returns_410(logged_in):
    tok = register_device(logged_in, TEST_MAC)

    r_missing = logged_in.post('/admin/device_delete', json={'mac': '00:11:22:33:44:55'})
    assert r_missing.status_code == 404

    r = logged_in.post('/admin/device_delete', json={'mac': TEST_MAC})
    assert r.status_code == 200
    assert r.get_json() == {'ok': True, 'reset_queued': True}
    assert db.get_device_owner_id(TEST_MAC) is None
    assert db.is_pending_device_reset(TEST_MAC) is True

    # Unauthenticated callers must still receive 403 (never leak 410)
    assert logged_in.get('/api/frame-config', headers={
        'X-Device-Mac': TEST_MAC, 'X-Device-Token': 'wrong',
    }).status_code == 403
    assert logged_in.post('/api/refresh', json={}, headers={
        'X-Device-Mac': TEST_MAC,
    }).status_code == 403

    # Authenticated device calls all receive 410 factory_reset signal
    hdrs = device_headers(TEST_MAC, tok)
    for resp in (
        logged_in.post('/api/register', json={'mac': TEST_MAC, 'password': tok}),
        logged_in.get('/api/frame-config', headers=hdrs),
        logged_in.post('/api/refresh', json={'mac': TEST_MAC, 'skip': True}, headers=hdrs),
        logged_in.get('/api/image-zip?version=0', headers=hdrs),
    ):
        assert resp.status_code == 410
        body = resp.get_json()
        assert body['error'] == 'device_deleted' and body['factory_reset'] is True

    # Must NOT have recreated the device row
    assert db.get_device_owner_id(TEST_MAC) is None

    # ACK via /api/deregister clears the pending reset flag
    ack = logged_in.post('/api/deregister', headers=hdrs)
    assert ack.status_code == 200
    assert db.is_pending_device_reset(TEST_MAC) is False
    assert logged_in.get('/api/frame-config', headers=hdrs).status_code == 403


def test_fresh_register_with_user_credentials_clears_pending_reset(logged_in):
    register_device(logged_in, TEST_MAC)
    assert logged_in.post('/admin/device_delete', json={'mac': TEST_MAC}).status_code == 200
    assert db.is_pending_device_reset(TEST_MAC) is True

    tok = register_device(logged_in, TEST_MAC)
    assert db.is_pending_device_reset(TEST_MAC) is False
    assert logged_in.get('/api/frame-config', headers=device_headers(TEST_MAC, tok)).status_code == 200


def test_token_cannot_auto_reregister_deleted_device(logged_in):
    tok = register_device(logged_in, TEST_MAC)
    assert logged_in.post('/api/deregister', headers=device_headers(TEST_MAC, tok)).status_code == 200
    r = logged_in.post('/api/register', json={'mac': TEST_MAC, 'password': tok})
    assert r.status_code == 403
    assert db.get_device_owner_id(TEST_MAC) is None
