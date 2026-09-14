# Tests for /api/update — last_seen tracking, fw_version recording, and
# kind=zip/bin asset-namespace selection for the Arduino/PlatformIO rewrite.
import time
import db
from tests.conftest import TEST_MAC, device_headers, register_device


def test_api_update_updates_last_seen_for_registered_device(client):
    register_device(client)
    before = int(time.time()) - 1
    r = client.get('/api/update?hw=XIAO-EE04-7in3', headers=device_headers())
    assert r.status_code in (200, 204)
    import routes.api as api_mod
    state = api_mod.load_state()
    assert TEST_MAC in state.get('last_seen', {}), "last_seen not recorded"
    assert state['last_seen'][TEST_MAC] >= before


def test_api_update_records_fw_version_header(client):
    register_device(client)
    r = client.get(
        '/api/update?hw=XIAO-EE04-7in3',
        headers={**device_headers(), 'X-Firmware-Version': '0.8.0'},
    )
    assert r.status_code in (200, 204)
    cfg = db.load_config(owner_id=1)
    dev = next(d for d in cfg['devices'] if d['mac'].lower() == TEST_MAC)
    assert dev.get('fw_version') == '0.8.0'


def test_api_update_no_last_seen_for_unknown_device(client):
    # No registered device — last_seen should NOT be touched.
    r = client.get('/api/update?hw=XIAO-EE04-7in3',
                   headers={'X-Device-Mac': TEST_MAC,
                            'X-Device-Token': 'deadbeef' * 4})
    # endpoint doesn't auth-gate, returns 204/200 based on update URL
    import routes.api as api_mod
    state = api_mod.load_state()
    assert TEST_MAC not in state.get('last_seen', {})


def test_api_update_kind_bin_uses_separate_asset_namespace(client, monkeypatch):
    import routes.api as api_mod
    # Only a .bin asset is cached, no .zip — kind=zip must miss, kind=bin
    # must hit. Bypasses the real GitHub call by seeding the cache directly.
    monkeypatch.setitem(api_mod._github_cache, 'tag', '9.9.9')
    monkeypatch.setitem(api_mod._github_cache, 'assets', {})
    monkeypatch.setitem(api_mod._github_cache, 'assets_bin',
                         {'XIAO-EE04-7in3': 'https://example.com/fw.bin'})
    monkeypatch.setitem(api_mod._github_cache, 'last_updated', time.time())

    r_zip = client.get('/api/update?hw=XIAO-EE04-7in3&version=0.1.0&kind=zip')
    assert r_zip.status_code == 204

    r_bin = client.get('/api/update?hw=XIAO-EE04-7in3&version=0.1.0&kind=bin')
    assert r_bin.status_code == 200
    assert r_bin.get_data(as_text=True) == 'https://example.com/fw.bin'


def test_api_update_kind_defaults_to_zip(client, monkeypatch):
    import routes.api as api_mod
    monkeypatch.setitem(api_mod._github_cache, 'tag', '9.9.9')
    monkeypatch.setitem(api_mod._github_cache, 'assets',
                         {'XIAO-EE04-7in3': 'https://example.com/fw.zip'})
    monkeypatch.setitem(api_mod._github_cache, 'assets_bin', {})
    monkeypatch.setitem(api_mod._github_cache, 'last_updated', time.time())

    r = client.get('/api/update?hw=XIAO-EE04-7in3&version=0.1.0')
    assert r.status_code == 200
    assert r.get_data(as_text=True) == 'https://example.com/fw.zip'
