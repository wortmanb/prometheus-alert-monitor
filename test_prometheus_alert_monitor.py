#!/usr/bin/env python3
"""Tests for Prometheus Alert Monitor."""

import json
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock

# Import the module
import prometheus_alert_monitor as pam


class TestAlert(unittest.TestCase):
    """Test Alert dataclass."""
    
    def test_basic_alert(self):
        alert = pam.Alert(
            name='TestAlert',
            state='firing',
            severity='warning',
        )
        self.assertEqual(alert.name, 'TestAlert')
        self.assertEqual(alert.state, 'firing')
        self.assertEqual(alert.severity, 'warning')
    
    def test_alert_with_labels(self):
        alert = pam.Alert(
            name='TestAlert',
            state='firing',
            severity='critical',
            labels={'namespace': 'test-ns', 'pod': 'test-pod'},
        )
        self.assertEqual(alert.namespace, 'test-ns')
        self.assertEqual(alert.instance, 'test-pod')
    
    def test_alert_summary(self):
        alert = pam.Alert(
            name='TestAlert',
            state='firing',
            severity='warning',
            annotations={'summary': 'This is a test alert'},
        )
        self.assertEqual(alert.summary, 'This is a test alert')
    
    def test_alert_summary_fallback(self):
        alert = pam.Alert(
            name='TestAlert',
            state='firing',
            severity='warning',
            annotations={'description': 'Test description'},
        )
        self.assertEqual(alert.summary, 'Test description')
    
    def test_alert_duration(self):
        now = datetime.now(timezone.utc)
        two_hours_ago = now - timedelta(hours=2, minutes=30)
        
        alert = pam.Alert(
            name='TestAlert',
            state='firing',
            severity='warning',
            active_at=two_hours_ago,
        )
        
        duration = alert.duration
        self.assertTrue('2h' in duration)
    
    def test_alert_duration_minutes(self):
        now = datetime.now(timezone.utc)
        minutes_ago = now - timedelta(minutes=45)
        
        alert = pam.Alert(
            name='TestAlert',
            state='firing',
            severity='warning',
            active_at=minutes_ago,
        )
        
        duration = alert.duration
        self.assertTrue('45m' in duration or '44m' in duration)


class TestSilence(unittest.TestCase):
    """Test Silence dataclass."""
    
    def test_basic_silence(self):
        silence = pam.Silence(
            id='test-id',
            matchers=[{'name': 'alertname', 'value': 'TestAlert'}],
            created_by='admin',
            comment='Testing',
            starts_at=datetime.now(timezone.utc),
            ends_at=datetime.now(timezone.utc) + timedelta(hours=1),
            state='active',
        )
        self.assertEqual(silence.id, 'test-id')
        self.assertEqual(silence.state, 'active')


class TestPrometheusClient(unittest.TestCase):
    """Test PrometheusClient."""
    
    def test_init(self):
        client = pam.PrometheusClient('http://localhost:9090')
        self.assertEqual(client.prometheus_url, 'http://localhost:9090')
        self.assertIsNone(client.alertmanager_url)
    
    def test_init_with_alertmanager(self):
        client = pam.PrometheusClient(
            'http://localhost:9090',
            'http://localhost:9093',
        )
        self.assertEqual(client.alertmanager_url, 'http://localhost:9093')
    
    def test_url_trailing_slash(self):
        client = pam.PrometheusClient('http://localhost:9090/')
        self.assertEqual(client.prometheus_url, 'http://localhost:9090')
    
    @patch('prometheus_alert_monitor.urllib.request.urlopen')
    def test_get_alerts(self, mock_urlopen):
        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps({
            'status': 'success',
            'data': {
                'alerts': [
                    {
                        'labels': {
                            'alertname': 'TestAlert',
                            'severity': 'warning',
                        },
                        'annotations': {
                            'summary': 'Test summary',
                        },
                        'state': 'firing',
                    }
                ]
            }
        }).encode()
        mock_response.__enter__ = MagicMock(return_value=mock_response)
        mock_response.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = mock_response
        
        client = pam.PrometheusClient('http://localhost:9090')
        alerts = client.get_alerts()
        
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].name, 'TestAlert')
        self.assertEqual(alerts[0].severity, 'warning')
        self.assertEqual(alerts[0].state, 'firing')


class TestAlertMonitor(unittest.TestCase):
    """Test AlertMonitor."""
    
    def setUp(self):
        self.client = pam.PrometheusClient('http://localhost:9090')
        self.monitor = pam.AlertMonitor(self.client)
    
    def test_severity_order(self):
        self.assertEqual(
            pam.AlertMonitor.SEVERITY_ORDER['critical'],
            0
        )
        self.assertEqual(
            pam.AlertMonitor.SEVERITY_ORDER['warning'],
            1
        )
    
    def test_exit_code_no_alerts(self):
        alerts = []
        code = self.monitor.get_exit_code(alerts)
        self.assertEqual(code, 0)
    
    def test_exit_code_warning(self):
        alerts = [
            pam.Alert(name='Test', state='firing', severity='warning'),
        ]
        code = self.monitor.get_exit_code(alerts)
        self.assertEqual(code, 1)
    
    def test_exit_code_critical(self):
        alerts = [
            pam.Alert(name='Test', state='firing', severity='critical'),
        ]
        code = self.monitor.get_exit_code(alerts)
        self.assertEqual(code, 2)
    
    def test_exit_code_pending_ignored(self):
        alerts = [
            pam.Alert(name='Test', state='pending', severity='critical'),
        ]
        code = self.monitor.get_exit_code(alerts)
        self.assertEqual(code, 0)  # pending doesn't count
    
    def test_format_json(self):
        alerts = [
            pam.Alert(
                name='TestAlert',
                state='firing',
                severity='warning',
                labels={'namespace': 'test'},
            ),
        ]
        silences = []
        
        output = self.monitor.format_json(alerts, silences)
        data = json.loads(output)
        
        self.assertEqual(data['summary']['firing'], 1)
        self.assertEqual(len(data['alerts']), 1)
        self.assertEqual(data['alerts'][0]['name'], 'TestAlert')
    
    def test_format_markdown(self):
        alerts = [
            pam.Alert(
                name='TestAlert',
                state='firing',
                severity='critical',
            ),
        ]
        silences = []
        
        output = self.monitor.format_markdown(alerts, silences)
        
        self.assertIn('# Prometheus Alert Report', output)
        self.assertIn('Firing: **1**', output)
        self.assertIn('CRITICAL', output)
        self.assertIn('TestAlert', output)


class TestConfigFunctions(unittest.TestCase):
    """Test config loading and saving."""
    
    @patch('prometheus_alert_monitor.Path.home')
    def test_load_missing_config(self, mock_home):
        mock_home.return_value = MagicMock()
        mock_home.return_value.__truediv__ = MagicMock(return_value=MagicMock())
        mock_home.return_value.__truediv__.return_value.__truediv__ = MagicMock()
        mock_home.return_value.__truediv__.return_value.__truediv__.return_value.exists.return_value = False
        
        config = pam.load_config()
        self.assertEqual(config, {})


class TestColorDisable(unittest.TestCase):
    """Test color disabling."""
    
    def test_disable_colors(self):
        # Save original
        original_red = pam.Colors.RED
        
        pam.Colors.disable()
        
        self.assertEqual(pam.Colors.RED, '')
        self.assertEqual(pam.Colors.GREEN, '')
        self.assertEqual(pam.Colors.BOLD, '')
        
        # Restore
        pam.Colors.RED = original_red


if __name__ == '__main__':
    unittest.main()
