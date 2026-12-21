# ==========================================================================================
# DESCRIPTION: Prometheus request metrics. Labels carry the route PATTERN only (no ids, no query
# strings), unmatched paths share one label, and /metrics is never served by the public app.
# ==========================================================================================
from prometheus_client import generate_latest


def _metrics_text():
    return generate_latest().decode()


def test_counts_requests_by_route_pattern(client):
    client.get('/api/does-not-matter?token=hunter2')
    text = _metrics_text()
    assert 'picframes_http_requests_total' in text
    assert 'picframes_http_request_duration_seconds_bucket' in text
    assert 'hunter2' not in text


def test_unmatched_paths_share_one_label(client):
    client.get('/wp-admin/setup.php')
    client.get('/.env')
    text = _metrics_text()
    assert 'route="unmatched"' in text
    assert 'wp-admin' not in text and '.env' not in text


def test_public_app_does_not_serve_metrics(client):
    res = client.get('/metrics', follow_redirects=False)
    assert b'picframes_http_requests_total' not in res.data


def test_metrics_listener_is_off_unless_configured():
    from metrics import start_metrics_server
    assert start_metrics_server({}) is None
