"""
CronRadar Python SDK Tests
"""

import os
import pytest
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import cronradar


@pytest.mark.parametrize('operation', [
    lambda: cronradar.monitor('test-job'),
    lambda: cronradar.start_job('test-job', schedule='0 * * * *'),
    lambda: cronradar.complete_job('test-job'),
    lambda: cronradar.fail_job('test-job', 'A sample failure'),
    lambda: cronradar.sync_monitor('test-job', '0 * * * *'),
    lambda: cronradar.sync_monitors([{'key': 'test-job', 'schedule': '0 * * * *'}]),
])
@patch('cronradar.urlopen')
def test_all_requests_identify_the_sdk_without_exposing_credentials(mock_urlopen, operation, monkeypatch):
    monkeypatch.setenv('CRONRADAR_API_KEY', 'test-api-key-123')
    mock_urlopen.return_value.status = 200

    operation()

    assert mock_urlopen.call_count == 1
    request = mock_urlopen.call_args.args[0]
    user_agent = request.get_header('User-agent')
    assert user_agent == f'CronRadar-Python/{cronradar.__version__} (+https://cronradar.com)'
    assert 'test-api-key-123' not in user_agent
    assert mock_urlopen.call_args.kwargs['timeout'] == 5


class TestMonitor:
    """Tests for the monitor() function."""

    def setup_method(self):
        """Set up test environment."""
        os.environ['CRONRADAR_API_KEY'] = 'test-api-key-123'

    def teardown_method(self):
        """Clean up test environment."""
        if 'CRONRADAR_API_KEY' in os.environ:
            del os.environ['CRONRADAR_API_KEY']

    @patch('cronradar.urlopen')
    def test_accepts_100_characters_and_skips_101_with_a_warning(self, mock_urlopen, capsys):
        """Keys are limited to 100 UTF-16 code units, like the server."""
        mock_urlopen.return_value = MagicMock(status=200)

        cronradar.monitor('k' * 100)
        cronradar.monitor('k' * 101)

        assert mock_urlopen.call_count == 1
        assert 'length 101 exceeds maximum of 100' in capsys.readouterr().err

    @patch('cronradar.urlopen')
    def test_counts_non_ascii_keys_in_utf16_code_units(self, mock_urlopen, capsys):
        """An emoji is two UTF-16 code units, so 50 of them fill the limit and 51 exceed it."""
        mock_urlopen.return_value = MagicMock(status=200)

        cronradar.monitor('\U0001F680' * 50)
        cronradar.monitor('\U0001F680' * 51)
        cronradar.monitor('\u00e9' * 100)

        assert mock_urlopen.call_count == 2
        assert 'length 102 exceeds maximum of 100' in capsys.readouterr().err

    @patch('cronradar.urlopen')
    def test_sends_get_request_to_correct_url(self, mock_urlopen):
        """Should send GET request to correct URL."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_urlopen.return_value = mock_response

        cronradar.monitor('test-job')

        assert mock_urlopen.called
        call_args = mock_urlopen.call_args
        request = call_args[0][0]
        assert '/api/v1/ping/test-job/test-api-key-123' in request.full_url
        assert request.method == 'GET'

    def test_does_not_throw_when_api_key_missing(self):
        """Should not throw when API key is missing."""
        del os.environ['CRONRADAR_API_KEY']

        # Should not raise
        cronradar.monitor('test-job')

    @patch('cronradar.urlopen')
    def test_url_encodes_special_characters(self, mock_urlopen):
        """Should URL encode special characters in monitor key."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_urlopen.return_value = mock_response

        cronradar.monitor('test job/special')

        request = mock_urlopen.call_args[0][0]
        assert 'test%20job%2Fspecial' in request.full_url

    @patch('cronradar.sync_monitor')
    @patch('cronradar._send_ping_internal')
    def test_triggers_sync_on_404_with_schedule(self, mock_ping, mock_sync):
        """Should trigger sync on 404 when schedule provided."""
        mock_ping.return_value = 404

        cronradar.monitor('test-job', schedule='* * * * *')

        mock_sync.assert_called_once()

    @patch('cronradar._send_ping_internal')
    def test_does_not_trigger_sync_on_404_without_schedule(self, mock_ping):
        """Should not trigger sync on 404 without schedule."""
        mock_ping.return_value = 404

        with patch('cronradar.sync_monitor') as mock_sync:
            cronradar.monitor('test-job')
            mock_sync.assert_not_called()

    @patch('cronradar.urlopen')
    def test_handles_network_errors_gracefully(self, mock_urlopen):
        """Should handle network errors gracefully."""
        mock_urlopen.side_effect = URLError('Connection refused')

        # Should not raise
        cronradar.monitor('test-job')


class TestStartJob:
    """Tests for the start_job() function."""

    def setup_method(self):
        os.environ['CRONRADAR_API_KEY'] = 'test-api-key-123'

    def teardown_method(self):
        if 'CRONRADAR_API_KEY' in os.environ:
            del os.environ['CRONRADAR_API_KEY']

    @patch('cronradar.urlopen')
    def test_sends_post_to_start_endpoint(self, mock_urlopen):
        """Should send POST to start endpoint."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_urlopen.return_value = mock_response

        cronradar.start_job('test-job')

        request = mock_urlopen.call_args[0][0]
        assert '/start' in request.full_url
        assert request.method == 'POST'

    @patch('cronradar.urlopen')
    def test_includes_schedule_query_param(self, mock_urlopen):
        """Should include schedule query param when provided."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_urlopen.return_value = mock_response

        cronradar.start_job('test-job', schedule='*/5 * * * *')

        request = mock_urlopen.call_args[0][0]
        assert 'schedule=' in request.full_url

    def test_does_not_throw_when_api_key_missing(self):
        """Should not throw when API key is missing."""
        del os.environ['CRONRADAR_API_KEY']

        # Should not raise
        cronradar.start_job('test-job')


class TestCompleteJob:
    """Tests for the complete_job() function."""

    def setup_method(self):
        os.environ['CRONRADAR_API_KEY'] = 'test-api-key-123'

    def teardown_method(self):
        if 'CRONRADAR_API_KEY' in os.environ:
            del os.environ['CRONRADAR_API_KEY']

    @patch('cronradar.urlopen')
    def test_sends_post_to_complete_endpoint(self, mock_urlopen):
        """Should send POST to complete endpoint."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_urlopen.return_value = mock_response

        cronradar.complete_job('test-job')

        request = mock_urlopen.call_args[0][0]
        assert '/complete' in request.full_url
        assert request.method == 'POST'

    def test_does_not_throw_when_api_key_missing(self):
        """Should not throw when API key is missing."""
        del os.environ['CRONRADAR_API_KEY']

        # Should not raise
        cronradar.complete_job('test-job')


class TestFailJob:
    """Tests for the fail_job() function."""

    def setup_method(self):
        os.environ['CRONRADAR_API_KEY'] = 'test-api-key-123'

    def teardown_method(self):
        if 'CRONRADAR_API_KEY' in os.environ:
            del os.environ['CRONRADAR_API_KEY']

    @patch('cronradar.urlopen')
    def test_sends_post_to_fail_endpoint(self, mock_urlopen):
        """Should send POST to fail endpoint."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_urlopen.return_value = mock_response

        cronradar.fail_job('test-job')

        request = mock_urlopen.call_args[0][0]
        assert '/fail' in request.full_url
        assert request.method == 'POST'

    @patch('cronradar.urlopen')
    def test_includes_message_query_param(self, mock_urlopen):
        """Should include message query param when provided."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_urlopen.return_value = mock_response

        cronradar.fail_job('test-job', message='Test error')

        request = mock_urlopen.call_args[0][0]
        assert 'message=' in request.full_url

    def test_does_not_throw_when_api_key_missing(self):
        """Should not throw when API key is missing."""
        del os.environ['CRONRADAR_API_KEY']

        # Should not raise
        cronradar.fail_job('test-job', 'error')


class TestJobContextManager:
    """Tests for the job() context manager."""

    def setup_method(self):
        os.environ['CRONRADAR_API_KEY'] = 'test-api-key-123'

    def teardown_method(self):
        if 'CRONRADAR_API_KEY' in os.environ:
            del os.environ['CRONRADAR_API_KEY']

    @patch('cronradar.complete_job')
    @patch('cronradar.start_job')
    def test_calls_start_and_complete_on_success(self, mock_start, mock_complete):
        """Should call start_job and complete_job on success."""
        with cronradar.job('test-job'):
            pass

        run_id = mock_start.call_args.kwargs['run_id']
        assert len(run_id) == 32
        mock_start.assert_called_once_with('test-job', None, run_id=run_id)
        mock_complete.assert_called_once_with('test-job', run_id=run_id)

    @patch('cronradar.fail_job')
    @patch('cronradar.start_job')
    def test_calls_start_and_fail_on_error(self, mock_start, mock_fail):
        """Should call start_job and fail_job on error."""
        with pytest.raises(ValueError):
            with cronradar.job('test-job'):
                raise ValueError('Test error')

        mock_start.assert_called_once()
        mock_fail.assert_called_once_with('test-job', 'Test error', run_id=mock_start.call_args.kwargs['run_id'])

    @patch('cronradar.urlopen')
    def test_nested_jobs_share_ids_only_with_their_own_terminal_reports(self, send):
        original = ValueError('inner failed')
        with cronradar.job('overlap', schedule='0 2 * * *'):
            with pytest.raises(ValueError) as caught:
                with cronradar.job('overlap', schedule='0 2 * * *'):
                    raise original
        assert caught.value is original
        urls = [urlsplit(call.args[0].full_url) for call in send.call_args_list]
        assert [url.path.split('/')[-1] for url in urls] == ['start', 'start', 'fail', 'complete']
        outer, inner, failed, completed = [parse_qs(url.query)['run_id'][0] for url in urls]
        assert outer != inner
        assert outer == completed
        assert inner == failed

    @patch('cronradar.urlopen')
    def test_manual_lifecycle_encodes_run_id_and_attempt(self, send):
        run_id = 'job / 2+3 & 4'
        cronradar.start_job('manual', '0 * * * *', run_id=run_id, attempt=0)
        cronradar.fail_job('manual', 'fail', run_id=run_id, attempt=0)
        cronradar.complete_job('manual', run_id=run_id, attempt=1)
        params = [parse_qs(urlsplit(c.args[0].full_url).query) for c in send.call_args_list]
        assert [q['run_id'] for q in params] == [[run_id]] * 3
        assert [q['attempt'] for q in params] == [['0'], ['0'], ['1']]
        assert params[0]['schedule'] == ['0 * * * *']
        assert params[1]['message'] == ['fail']

    @patch('cronradar.urlopen')
    def test_invalid_metadata_does_not_drop_reports(self, send):
        for run_id in [23, '   ', 'x' * 129, '🐍' * 65, '\ud800', None]:
            cronradar.complete_job('manual', run_id=run_id, attempt=0)
            assert not urlsplit(send.call_args.args[0].full_url).query
        for attempt in [-1, True, 0.5, 2147483648]:
            cronradar.complete_job('manual', run_id='valid', attempt=attempt)
            assert urlsplit(send.call_args.args[0].full_url).query == 'run_id=valid'
        assert send.call_count == 10

    @patch('cronradar.uuid4', side_effect=OSError)
    @patch('cronradar.urlopen')
    def test_failures_in_diagnostics_preserve_the_job_exception(self, send, _):
        class BrokenMessage(Exception):
            def __str__(self):
                raise RuntimeError('no message')

        original = BrokenMessage()
        with pytest.raises(BrokenMessage) as caught:
            with cronradar.job('test-job'):
                raise original
        assert original is caught.value
        assert send.call_count == 2
        assert parse_qs(urlsplit(send.call_args.args[0].full_url).query) == {'message': ['Job failed']}

    @patch('cronradar.fail_job')
    @patch('cronradar.start_job')
    def test_re_raises_exception(self, mock_start, mock_fail):
        """Should re-raise the original exception."""
        with pytest.raises(ValueError, match='Test error'):
            with cronradar.job('test-job'):
                raise ValueError('Test error')


class TestSyncMonitor:
    """Tests for the sync_monitor() function."""

    def setup_method(self):
        os.environ['CRONRADAR_API_KEY'] = 'test-api-key-123'

    def teardown_method(self):
        if 'CRONRADAR_API_KEY' in os.environ:
            del os.environ['CRONRADAR_API_KEY']

    @patch('cronradar.urlopen')
    def test_sends_post_to_api_sync(self, mock_urlopen):
        """Should send POST to /api/v1/sync."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_urlopen.return_value = mock_response

        cronradar.sync_monitor('test-job', '* * * * *')

        request = mock_urlopen.call_args[0][0]
        assert '/api/v1/sync' in request.full_url
        assert request.method == 'POST'

    @patch('cronradar.urlopen')
    def test_includes_basic_auth_header(self, mock_urlopen):
        """Should include Basic auth header."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_urlopen.return_value = mock_response

        cronradar.sync_monitor('test-job', '* * * * *')

        request = mock_urlopen.call_args[0][0]
        auth_header = request.get_header('Authorization')
        assert auth_header.startswith('Basic ')

    @patch('cronradar.urlopen')
    def test_sends_correct_payload_structure(self, mock_urlopen):
        """Should send correct JSON payload."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_urlopen.return_value = mock_response

        cronradar.sync_monitor('test-job', '*/5 * * * *')

        request = mock_urlopen.call_args[0][0]
        import json
        body = json.loads(request.data.decode('utf-8'))
        assert body['monitors'][0]['key'] == 'test-job'
        assert body['monitors'][0]['schedule'] == '*/5 * * * *'
        assert body['monitors'][0]['gracePeriod'] == 60

    def test_does_not_throw_when_api_key_missing(self):
        """Should not throw when API key is missing."""
        del os.environ['CRONRADAR_API_KEY']

        # Should not raise
        cronradar.sync_monitor('test-job', '* * * * *')


class TestGenerateReadableName:
    """Tests for the _generate_readable_name() function."""

    def test_converts_kebab_case(self):
        """Should convert kebab-case to Title Case."""
        result = cronradar._generate_readable_name('check-overdue-pings')
        assert result == 'Check Overdue Pings'

    def test_converts_snake_case(self):
        """Should convert snake_case to Title Case."""
        result = cronradar._generate_readable_name('check_overdue_pings')
        assert result == 'Check Overdue Pings'

    def test_handles_pascal_case(self):
        """Should handle PascalCase."""
        result = cronradar._generate_readable_name('CheckOverduePings')
        assert 'Check' in result
        assert 'Overdue' in result

    def test_handles_empty_string(self):
        """Should handle empty string."""
        result = cronradar._generate_readable_name('')
        assert result == ''

    def test_handles_simple_key(self):
        """Should capitalize simple key."""
        result = cronradar._generate_readable_name('backup')
        assert result == 'Backup'


class TestDetectSource:
    """Tests for the _detect_source() function."""

    def test_returns_manual_by_default(self):
        """Should return 'manual' by default."""
        result = cronradar._detect_source()
        assert result in ['manual', 'celery', 'airflow', 'apscheduler',
                          'celery-direct', 'airflow-direct', 'django-direct', 'flask-direct']


class TestDayMatching:
    """APScheduler requires both day fields to match, so the SDK sends dayMatching=both for it."""

    def setup_method(self):
        os.environ['CRONRADAR_API_KEY'] = 'test-api-key-123'

    def teardown_method(self):
        os.environ.pop('CRONRADAR_API_KEY', None)

    @staticmethod
    def _body(mock_urlopen):
        import json
        return json.loads(mock_urlopen.call_args[0][0].data)

    @patch('cronradar.urlopen')
    def test_sync_monitor_sends_both_for_apscheduler(self, mock_urlopen):
        cronradar.sync_monitor('test-job', '0 9 1 * 1', source='apscheduler')
        assert self._body(mock_urlopen)['monitors'][0]['dayMatching'] == 'both'

    @patch('cronradar.urlopen')
    def test_sync_monitor_sends_nothing_for_other_sources(self, mock_urlopen):
        cronradar.sync_monitor('test-job', '0 9 1 * 1', source='airflow')
        assert 'dayMatching' not in self._body(mock_urlopen)['monitors'][0]

    @patch('cronradar.urlopen')
    def test_explicit_day_matching_overrides_source(self, mock_urlopen):
        cronradar.sync_monitor('test-job', '0 9 1 * 1', source='apscheduler', day_matching='either')
        assert self._body(mock_urlopen)['monitors'][0]['dayMatching'] == 'either'

    @patch('cronradar.urlopen')
    def test_invalid_day_matching_is_not_sent(self, mock_urlopen):
        cronradar.sync_monitor('test-job', '0 9 1 * 1', source='airflow', day_matching='sometimes')
        assert 'dayMatching' not in self._body(mock_urlopen)['monitors'][0]

    @patch('cronradar.urlopen')
    def test_sync_monitors_sends_per_monitor_value_and_apscheduler_default(self, mock_urlopen):
        cronradar.sync_monitors([
            {'key': 'a', 'schedule': '0 9 1 * 1'},
            {'key': 'b', 'schedule': '0 9 1 * 1', 'day_matching': 'either'},
        ], source='apscheduler')
        a, b = self._body(mock_urlopen)['monitors']
        assert a['dayMatching'] == 'both'
        assert b['dayMatching'] == 'either'

    @patch('cronradar.urlopen')
    def test_sync_monitors_sends_nothing_for_other_sources(self, mock_urlopen):
        cronradar.sync_monitors([{'key': 'a', 'schedule': '0 9 1 * 1'}], source='airflow')
        assert 'dayMatching' not in self._body(mock_urlopen)['monitors'][0]

    @patch('cronradar._detect_source', return_value='apscheduler')
    @patch('cronradar.urlopen')
    def test_lifecycle_ping_with_schedule_carries_day_matching(self, mock_urlopen, _):
        cronradar.start_job('test-job', schedule='0 9 1 * 1')
        assert 'dayMatching=both' in mock_urlopen.call_args[0][0].full_url

    @patch('cronradar._detect_source', return_value='apscheduler')
    @patch('cronradar.urlopen')
    def test_lifecycle_ping_without_schedule_omits_it(self, mock_urlopen, _):
        cronradar.start_job('test-job')
        assert 'dayMatching' not in mock_urlopen.call_args[0][0].full_url
