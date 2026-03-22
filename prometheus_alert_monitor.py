#!/usr/bin/env python3
"""
Prometheus Alert Monitor - CLI for monitoring Prometheus/Alertmanager alerts.

Features:
- Show firing, pending, and silenced alerts
- Group alerts by severity (critical, warning, info)
- Alert history and timeline
- Watch mode for continuous monitoring
- Multiple output formats (terminal, JSON, markdown)
- CI/CD friendly exit codes

Zero external dependencies - pure Python stdlib.
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.request
import urllib.error
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


# ANSI colors
class Colors:
    RED = '\033[91m'
    YELLOW = '\033[93m'
    GREEN = '\033[92m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    MAGENTA = '\033[95m'
    WHITE = '\033[97m'
    GRAY = '\033[90m'
    BOLD = '\033[1m'
    DIM = '\033[2m'
    RESET = '\033[0m'

    @classmethod
    def disable(cls):
        for attr in dir(cls):
            if attr.isupper() and not attr.startswith('_'):
                setattr(cls, attr, '')


# Auto-disable colors if not a TTY
if not sys.stdout.isatty():
    Colors.disable()


@dataclass
class Alert:
    """Represents a Prometheus alert."""
    name: str
    state: str  # firing, pending, resolved
    severity: str  # critical, warning, info, none
    labels: dict = field(default_factory=dict)
    annotations: dict = field(default_factory=dict)
    active_at: Optional[datetime] = None
    value: Optional[str] = None
    fingerprint: str = ""
    generator_url: str = ""
    
    @property
    def summary(self) -> str:
        return self.annotations.get('summary', self.annotations.get('description', self.name))
    
    @property
    def instance(self) -> str:
        return self.labels.get('instance', self.labels.get('pod', self.labels.get('node', 'unknown')))
    
    @property
    def namespace(self) -> str:
        return self.labels.get('namespace', '')
    
    @property
    def duration(self) -> str:
        if not self.active_at:
            return 'unknown'
        delta = datetime.now(timezone.utc) - self.active_at
        seconds = int(delta.total_seconds())
        if seconds < 60:
            return f'{seconds}s'
        elif seconds < 3600:
            return f'{seconds // 60}m'
        elif seconds < 86400:
            return f'{seconds // 3600}h {(seconds % 3600) // 60}m'
        else:
            return f'{seconds // 86400}d {(seconds % 86400) // 3600}h'


@dataclass 
class Silence:
    """Represents an Alertmanager silence."""
    id: str
    matchers: list
    created_by: str
    comment: str
    starts_at: datetime
    ends_at: datetime
    state: str  # active, pending, expired


class PrometheusClient:
    """Client for Prometheus and Alertmanager APIs."""
    
    def __init__(self, prometheus_url: str, alertmanager_url: Optional[str] = None, timeout: int = 10):
        self.prometheus_url = prometheus_url.rstrip('/')
        self.alertmanager_url = alertmanager_url.rstrip('/') if alertmanager_url else None
        self.timeout = timeout
    
    def _request(self, url: str) -> dict:
        """Make HTTP request and return JSON response."""
        try:
            req = urllib.request.Request(url)
            req.add_header('Accept', 'application/json')
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.URLError as e:
            raise ConnectionError(f"Failed to connect to {url}: {e}")
        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON response from {url}: {e}")
    
    def get_alerts(self) -> list[Alert]:
        """Get alerts from Prometheus API."""
        url = f"{self.prometheus_url}/api/v1/alerts"
        data = self._request(url)
        
        if data.get('status') != 'success':
            raise ValueError(f"Prometheus API error: {data.get('error', 'unknown')}")
        
        alerts = []
        for alert_data in data.get('data', {}).get('alerts', []):
            labels = alert_data.get('labels', {})
            annotations = alert_data.get('annotations', {})
            
            # Parse activeAt timestamp
            active_at = None
            if 'activeAt' in alert_data:
                try:
                    active_at_str = alert_data['activeAt']
                    # Handle various timestamp formats
                    if 'Z' in active_at_str:
                        active_at_str = active_at_str.replace('Z', '+00:00')
                    active_at = datetime.fromisoformat(active_at_str)
                except (ValueError, TypeError):
                    pass
            
            alert = Alert(
                name=labels.get('alertname', 'unknown'),
                state=alert_data.get('state', 'unknown'),
                severity=labels.get('severity', 'none'),
                labels=labels,
                annotations=annotations,
                active_at=active_at,
                value=alert_data.get('value'),
                fingerprint=alert_data.get('fingerprint', ''),
            )
            alerts.append(alert)
        
        return alerts
    
    def get_alertmanager_alerts(self) -> list[Alert]:
        """Get alerts from Alertmanager API."""
        if not self.alertmanager_url:
            return []
        
        url = f"{self.alertmanager_url}/api/v2/alerts"
        try:
            data = self._request(url)
        except ConnectionError:
            return []
        
        alerts = []
        for alert_data in data:
            labels = alert_data.get('labels', {})
            annotations = alert_data.get('annotations', {})
            
            # Parse startsAt timestamp
            active_at = None
            if 'startsAt' in alert_data:
                try:
                    starts_at_str = alert_data['startsAt']
                    if 'Z' in starts_at_str:
                        starts_at_str = starts_at_str.replace('Z', '+00:00')
                    # Handle nanoseconds
                    starts_at_str = re.sub(r'\.(\d{3})\d+', r'.\1', starts_at_str)
                    active_at = datetime.fromisoformat(starts_at_str)
                except (ValueError, TypeError):
                    pass
            
            status = alert_data.get('status', {})
            state = status.get('state', 'active')
            if state == 'active':
                state = 'firing'
            elif state == 'suppressed':
                state = 'silenced'
            
            alert = Alert(
                name=labels.get('alertname', 'unknown'),
                state=state,
                severity=labels.get('severity', 'none'),
                labels=labels,
                annotations=annotations,
                active_at=active_at,
                fingerprint=alert_data.get('fingerprint', ''),
                generator_url=alert_data.get('generatorURL', ''),
            )
            alerts.append(alert)
        
        return alerts
    
    def get_silences(self) -> list[Silence]:
        """Get active silences from Alertmanager."""
        if not self.alertmanager_url:
            return []
        
        url = f"{self.alertmanager_url}/api/v2/silences"
        try:
            data = self._request(url)
        except ConnectionError:
            return []
        
        silences = []
        for silence_data in data:
            # Parse timestamps
            starts_at = None
            ends_at = None
            try:
                starts_at_str = silence_data.get('startsAt', '')
                ends_at_str = silence_data.get('endsAt', '')
                if starts_at_str:
                    starts_at_str = starts_at_str.replace('Z', '+00:00')
                    starts_at_str = re.sub(r'\.(\d{3})\d+', r'.\1', starts_at_str)
                    starts_at = datetime.fromisoformat(starts_at_str)
                if ends_at_str:
                    ends_at_str = ends_at_str.replace('Z', '+00:00')
                    ends_at_str = re.sub(r'\.(\d{3})\d+', r'.\1', ends_at_str)
                    ends_at = datetime.fromisoformat(ends_at_str)
            except (ValueError, TypeError):
                pass
            
            silence = Silence(
                id=silence_data.get('id', ''),
                matchers=silence_data.get('matchers', []),
                created_by=silence_data.get('createdBy', 'unknown'),
                comment=silence_data.get('comment', ''),
                starts_at=starts_at,
                ends_at=ends_at,
                state=silence_data.get('status', {}).get('state', 'unknown'),
            )
            silences.append(silence)
        
        return silences
    
    def get_rules(self) -> dict:
        """Get alerting rules from Prometheus."""
        url = f"{self.prometheus_url}/api/v1/rules"
        data = self._request(url)
        
        if data.get('status') != 'success':
            raise ValueError(f"Prometheus API error: {data.get('error', 'unknown')}")
        
        return data.get('data', {})


class AlertMonitor:
    """Main alert monitoring class."""
    
    SEVERITY_ORDER = {'critical': 0, 'warning': 1, 'info': 2, 'none': 3}
    SEVERITY_COLORS = {
        'critical': Colors.RED,
        'warning': Colors.YELLOW,
        'info': Colors.BLUE,
        'none': Colors.GRAY,
    }
    STATE_ICONS = {
        'firing': '🔥',
        'pending': '⏳',
        'silenced': '🔇',
        'resolved': '✓',
        'inactive': '○',
    }
    
    def __init__(self, client: PrometheusClient):
        self.client = client
    
    def get_all_alerts(self) -> list[Alert]:
        """Get alerts from all sources, deduplicated."""
        alerts = []
        seen_fingerprints = set()
        
        # Get from Prometheus first
        try:
            prom_alerts = self.client.get_alerts()
            for alert in prom_alerts:
                if alert.fingerprint and alert.fingerprint in seen_fingerprints:
                    continue
                alerts.append(alert)
                if alert.fingerprint:
                    seen_fingerprints.add(alert.fingerprint)
        except Exception as e:
            print(f"{Colors.YELLOW}Warning: Could not fetch from Prometheus: {e}{Colors.RESET}", file=sys.stderr)
        
        # Supplement with Alertmanager
        try:
            am_alerts = self.client.get_alertmanager_alerts()
            for alert in am_alerts:
                if alert.fingerprint and alert.fingerprint in seen_fingerprints:
                    continue
                alerts.append(alert)
                if alert.fingerprint:
                    seen_fingerprints.add(alert.fingerprint)
        except Exception as e:
            print(f"{Colors.YELLOW}Warning: Could not fetch from Alertmanager: {e}{Colors.RESET}", file=sys.stderr)
        
        # Sort by severity, then by name
        alerts.sort(key=lambda a: (self.SEVERITY_ORDER.get(a.severity, 3), a.name))
        
        return alerts
    
    def format_terminal(self, alerts: list[Alert], silences: list[Silence], verbose: bool = False) -> str:
        """Format alerts for terminal output."""
        lines = []
        
        # Header
        lines.append(f"{Colors.BOLD}Prometheus Alert Status{Colors.RESET}")
        lines.append("=" * 60)
        lines.append("")
        
        # Count by state and severity
        firing = [a for a in alerts if a.state == 'firing']
        pending = [a for a in alerts if a.state == 'pending']
        silenced = [a for a in alerts if a.state == 'silenced']
        
        # Summary line
        summary_parts = []
        if firing:
            summary_parts.append(f"{Colors.RED}🔥 {len(firing)} Firing{Colors.RESET}")
        if pending:
            summary_parts.append(f"{Colors.YELLOW}⏳ {len(pending)} Pending{Colors.RESET}")
        if silenced:
            summary_parts.append(f"{Colors.GRAY}🔇 {len(silenced)} Silenced{Colors.RESET}")
        
        if not summary_parts:
            lines.append(f"{Colors.GREEN}✓ No active alerts{Colors.RESET}")
        else:
            lines.append(" | ".join(summary_parts))
        lines.append("")
        
        # Group alerts by severity
        if firing or pending:
            lines.append(f"{Colors.BOLD}Active Alerts{Colors.RESET}")
            lines.append("-" * 40)
            
            # Group by severity
            by_severity = defaultdict(list)
            for alert in firing + pending:
                by_severity[alert.severity].append(alert)
            
            for severity in ['critical', 'warning', 'info', 'none']:
                if severity not in by_severity:
                    continue
                
                severity_alerts = by_severity[severity]
                color = self.SEVERITY_COLORS.get(severity, Colors.RESET)
                lines.append(f"\n  {color}{Colors.BOLD}{severity.upper()}{Colors.RESET} ({len(severity_alerts)})")
                
                for alert in severity_alerts:
                    icon = self.STATE_ICONS.get(alert.state, '?')
                    lines.append(f"    {icon} {Colors.BOLD}{alert.name}{Colors.RESET}")
                    
                    # Instance/namespace info
                    location_parts = []
                    if alert.namespace:
                        location_parts.append(f"ns:{alert.namespace}")
                    if alert.instance and alert.instance != 'unknown':
                        location_parts.append(f"instance:{alert.instance}")
                    if location_parts:
                        lines.append(f"       {Colors.DIM}{', '.join(location_parts)}{Colors.RESET}")
                    
                    # Summary
                    if alert.summary and alert.summary != alert.name:
                        summary = alert.summary[:80] + ('...' if len(alert.summary) > 80 else '')
                        lines.append(f"       {summary}")
                    
                    # Duration
                    lines.append(f"       {Colors.DIM}Active for: {alert.duration}{Colors.RESET}")
                    
                    if verbose:
                        # Show all labels
                        lines.append(f"       {Colors.DIM}Labels: {json.dumps(alert.labels, indent=None)}{Colors.RESET}")
            
            lines.append("")
        
        # Show silenced alerts separately
        if silenced:
            lines.append(f"{Colors.BOLD}Silenced Alerts{Colors.RESET}")
            lines.append("-" * 40)
            for alert in silenced:
                lines.append(f"  🔇 {Colors.DIM}{alert.name}{Colors.RESET}")
                if alert.summary and alert.summary != alert.name:
                    summary = alert.summary[:60] + ('...' if len(alert.summary) > 60 else '')
                    lines.append(f"     {Colors.DIM}{summary}{Colors.RESET}")
            lines.append("")
        
        # Show active silences
        active_silences = [s for s in silences if s.state == 'active']
        if active_silences:
            lines.append(f"{Colors.BOLD}Active Silences{Colors.RESET}")
            lines.append("-" * 40)
            for silence in active_silences:
                matchers_str = ', '.join(
                    f"{m.get('name')}={m.get('value')}" 
                    for m in silence.matchers
                )
                ends_in = "unknown"
                if silence.ends_at:
                    delta = silence.ends_at - datetime.now(timezone.utc)
                    if delta.total_seconds() > 0:
                        hours = int(delta.total_seconds() / 3600)
                        mins = int((delta.total_seconds() % 3600) / 60)
                        ends_in = f"{hours}h {mins}m"
                    else:
                        ends_in = "expired"
                
                lines.append(f"  🔇 {Colors.DIM}{matchers_str}{Colors.RESET}")
                lines.append(f"     By: {silence.created_by} | Ends in: {ends_in}")
                if silence.comment:
                    lines.append(f"     Comment: {silence.comment[:60]}")
            lines.append("")
        
        lines.append("=" * 60)
        
        return '\n'.join(lines)
    
    def format_json(self, alerts: list[Alert], silences: list[Silence]) -> str:
        """Format alerts as JSON."""
        data = {
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'summary': {
                'firing': len([a for a in alerts if a.state == 'firing']),
                'pending': len([a for a in alerts if a.state == 'pending']),
                'silenced': len([a for a in alerts if a.state == 'silenced']),
                'total': len(alerts),
            },
            'alerts': [
                {
                    'name': a.name,
                    'state': a.state,
                    'severity': a.severity,
                    'summary': a.summary,
                    'instance': a.instance,
                    'namespace': a.namespace,
                    'duration': a.duration,
                    'labels': a.labels,
                    'annotations': a.annotations,
                    'active_at': a.active_at.isoformat() if a.active_at else None,
                }
                for a in alerts
            ],
            'silences': [
                {
                    'id': s.id,
                    'matchers': s.matchers,
                    'created_by': s.created_by,
                    'comment': s.comment,
                    'state': s.state,
                    'ends_at': s.ends_at.isoformat() if s.ends_at else None,
                }
                for s in silences if s.state == 'active'
            ],
        }
        return json.dumps(data, indent=2)
    
    def format_markdown(self, alerts: list[Alert], silences: list[Silence]) -> str:
        """Format alerts as Markdown."""
        lines = []
        now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        
        lines.append(f"# Prometheus Alert Report")
        lines.append(f"*Generated: {now}*\n")
        
        firing = [a for a in alerts if a.state == 'firing']
        pending = [a for a in alerts if a.state == 'pending']
        silenced = [a for a in alerts if a.state == 'silenced']
        
        # Summary
        lines.append("## Summary")
        if not alerts:
            lines.append("✅ **No active alerts**")
        else:
            lines.append(f"- 🔥 Firing: **{len(firing)}**")
            lines.append(f"- ⏳ Pending: **{len(pending)}**")
            lines.append(f"- 🔇 Silenced: **{len(silenced)}**")
        lines.append("")
        
        # Active alerts
        if firing or pending:
            lines.append("## Active Alerts")
            lines.append("")
            lines.append("| Severity | State | Alert | Instance | Duration |")
            lines.append("|----------|-------|-------|----------|----------|")
            
            for alert in firing + pending:
                icon = '🔥' if alert.state == 'firing' else '⏳'
                instance = alert.instance[:20] if alert.instance else '-'
                lines.append(f"| {alert.severity.upper()} | {icon} {alert.state} | {alert.name} | {instance} | {alert.duration} |")
            lines.append("")
        
        # Silenced alerts
        if silenced:
            lines.append("## Silenced Alerts")
            lines.append("")
            for alert in silenced:
                lines.append(f"- 🔇 **{alert.name}**: {alert.summary[:60]}")
            lines.append("")
        
        # Active silences
        active_silences = [s for s in silences if s.state == 'active']
        if active_silences:
            lines.append("## Active Silences")
            lines.append("")
            for silence in active_silences:
                matchers_str = ', '.join(
                    f"`{m.get('name')}={m.get('value')}`" 
                    for m in silence.matchers
                )
                lines.append(f"- {matchers_str}")
                lines.append(f"  - By: {silence.created_by}")
                if silence.comment:
                    lines.append(f"  - Comment: {silence.comment}")
            lines.append("")
        
        return '\n'.join(lines)
    
    def get_exit_code(self, alerts: list[Alert]) -> int:
        """Determine exit code based on alert state.
        
        0 = No active alerts (healthy)
        1 = Warning alerts only
        2 = Critical alerts firing
        """
        firing = [a for a in alerts if a.state == 'firing']
        
        if not firing:
            return 0
        
        critical = [a for a in firing if a.severity == 'critical']
        if critical:
            return 2
        
        return 1


def load_config() -> dict:
    """Load configuration from file."""
    config_path = Path.home() / '.config' / 'prometheus-alert-monitor' / 'config.json'
    
    if config_path.exists():
        try:
            with open(config_path) as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            pass
    
    return {}


def save_config(config: dict):
    """Save configuration to file."""
    config_dir = Path.home() / '.config' / 'prometheus-alert-monitor'
    config_dir.mkdir(parents=True, exist_ok=True)
    
    config_path = config_dir / 'config.json'
    with open(config_path, 'w') as f:
        json.dump(config, f, indent=2)


def cmd_init(args):
    """Initialize configuration file."""
    config = {
        'prometheus_url': 'http://localhost:9090',
        'alertmanager_url': 'http://localhost:9093',
        'timeout': 10,
    }
    
    # Try to auto-detect from common k8s setups
    k8s_prom_urls = [
        'http://prometheus-server.prometheus.svc.cluster.local',
        'http://prometheus.prometheus.svc.cluster.local',
        'http://prometheus-operated.prometheus.svc.cluster.local:9090',
    ]
    
    save_config(config)
    
    config_path = Path.home() / '.config' / 'prometheus-alert-monitor' / 'config.json'
    print(f"{Colors.GREEN}✓{Colors.RESET} Created config at {config_path}")
    print(f"\nEdit the file to set your Prometheus/Alertmanager URLs.")
    print(f"\nExample:")
    print(f"  prometheus_url: http://prometheus.lab.thewortmans.org:9090")
    print(f"  alertmanager_url: http://alertmanager.lab.thewortmans.org:9093")


def cmd_status(args):
    """Show current alert status (default command)."""
    config = load_config()
    
    prometheus_url = args.prometheus_url or config.get('prometheus_url') or os.environ.get('PROMETHEUS_URL', 'http://localhost:9090')
    alertmanager_url = args.alertmanager_url or config.get('alertmanager_url') or os.environ.get('ALERTMANAGER_URL')
    
    client = PrometheusClient(prometheus_url, alertmanager_url, timeout=args.timeout)
    monitor = AlertMonitor(client)
    
    try:
        alerts = monitor.get_all_alerts()
        silences = client.get_silences() if alertmanager_url else []
    except ConnectionError as e:
        print(f"{Colors.RED}Error: {e}{Colors.RESET}", file=sys.stderr)
        return 3
    except ValueError as e:
        print(f"{Colors.RED}Error: {e}{Colors.RESET}", file=sys.stderr)
        return 3
    
    # Filter by severity if requested
    if args.severity:
        severities = [s.strip().lower() for s in args.severity.split(',')]
        alerts = [a for a in alerts if a.severity in severities]
    
    # Filter by state if requested
    if args.state:
        states = [s.strip().lower() for s in args.state.split(',')]
        alerts = [a for a in alerts if a.state in states]
    
    # Format output
    if args.json:
        print(monitor.format_json(alerts, silences))
    elif args.markdown:
        print(monitor.format_markdown(alerts, silences))
    else:
        print(monitor.format_terminal(alerts, silences, verbose=args.verbose))
    
    return monitor.get_exit_code(alerts)


def cmd_firing(args):
    """Show only firing alerts."""
    args.state = 'firing'
    return cmd_status(args)


def cmd_rules(args):
    """Show alerting rules."""
    config = load_config()
    
    prometheus_url = args.prometheus_url or config.get('prometheus_url') or os.environ.get('PROMETHEUS_URL', 'http://localhost:9090')
    
    client = PrometheusClient(prometheus_url, timeout=args.timeout)
    
    try:
        rules_data = client.get_rules()
    except (ConnectionError, ValueError) as e:
        print(f"{Colors.RED}Error: {e}{Colors.RESET}", file=sys.stderr)
        return 3
    
    if args.json:
        print(json.dumps(rules_data, indent=2))
        return 0
    
    lines = []
    lines.append(f"{Colors.BOLD}Alerting Rules{Colors.RESET}")
    lines.append("=" * 60)
    lines.append("")
    
    total_rules = 0
    active_rules = 0
    
    for group in rules_data.get('groups', []):
        group_name = group.get('name', 'unknown')
        rules = [r for r in group.get('rules', []) if r.get('type') == 'alerting']
        
        if not rules:
            continue
        
        lines.append(f"{Colors.BOLD}📁 {group_name}{Colors.RESET}")
        
        for rule in rules:
            total_rules += 1
            name = rule.get('name', 'unknown')
            state = rule.get('state', 'unknown')
            health = rule.get('health', 'unknown')
            
            if state == 'firing':
                active_rules += 1
                icon = '🔥'
                color = Colors.RED
            elif state == 'pending':
                icon = '⏳'
                color = Colors.YELLOW
            else:
                icon = '○'
                color = Colors.GREEN
            
            severity = rule.get('labels', {}).get('severity', 'none')
            lines.append(f"  {icon} {color}{name}{Colors.RESET} [{severity}]")
            
            if args.verbose:
                query = rule.get('query', '')[:60]
                lines.append(f"     {Colors.DIM}Query: {query}...{Colors.RESET}")
        
        lines.append("")
    
    lines.append("-" * 60)
    lines.append(f"Total: {total_rules} rules | Active: {active_rules}")
    
    print('\n'.join(lines))
    return 0


def cmd_watch(args):
    """Watch alerts continuously."""
    print(f"{Colors.BOLD}Watching alerts... (Ctrl+C to stop){Colors.RESET}\n")
    
    try:
        while True:
            # Clear screen
            print("\033[2J\033[H", end='')
            
            # Get and display alerts
            exit_code = cmd_status(args)
            
            # Show timestamp
            now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            print(f"\n{Colors.DIM}Last updated: {now} | Refresh: {args.interval}s | Press Ctrl+C to stop{Colors.RESET}")
            
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print(f"\n{Colors.GREEN}✓{Colors.RESET} Stopped watching")
        return 0


def cmd_test(args):
    """Test connectivity to Prometheus/Alertmanager."""
    config = load_config()
    
    prometheus_url = args.prometheus_url or config.get('prometheus_url') or os.environ.get('PROMETHEUS_URL', 'http://localhost:9090')
    alertmanager_url = args.alertmanager_url or config.get('alertmanager_url') or os.environ.get('ALERTMANAGER_URL')
    
    print(f"{Colors.BOLD}Testing connectivity...{Colors.RESET}\n")
    
    # Test Prometheus
    print(f"Prometheus: {prometheus_url}")
    try:
        client = PrometheusClient(prometheus_url, timeout=args.timeout)
        alerts = client.get_alerts()
        print(f"  {Colors.GREEN}✓{Colors.RESET} Connected - {len(alerts)} alerts")
    except Exception as e:
        print(f"  {Colors.RED}✗{Colors.RESET} Failed: {e}")
    
    # Test Alertmanager
    if alertmanager_url:
        print(f"\nAlertmanager: {alertmanager_url}")
        try:
            client = PrometheusClient(prometheus_url, alertmanager_url, timeout=args.timeout)
            alerts = client.get_alertmanager_alerts()
            silences = client.get_silences()
            print(f"  {Colors.GREEN}✓{Colors.RESET} Connected - {len(alerts)} alerts, {len([s for s in silences if s.state == 'active'])} active silences")
        except Exception as e:
            print(f"  {Colors.RED}✗{Colors.RESET} Failed: {e}")
    else:
        print(f"\n{Colors.YELLOW}⚠{Colors.RESET} Alertmanager URL not configured")
    
    return 0


def main():
    parser = argparse.ArgumentParser(
        description='Monitor Prometheus/Alertmanager alerts from the command line.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s                          # Show current alert status
  %(prog)s firing                   # Show only firing alerts
  %(prog)s --severity critical      # Filter by severity
  %(prog)s --json                   # JSON output
  %(prog)s watch                    # Continuous monitoring
  %(prog)s rules                    # Show alerting rules
  %(prog)s test                     # Test connectivity

Environment variables:
  PROMETHEUS_URL      Prometheus server URL (default: http://localhost:9090)
  ALERTMANAGER_URL    Alertmanager URL (optional)
        """
    )
    
    # Global options
    parser.add_argument('--prometheus-url', '-p', help='Prometheus URL')
    parser.add_argument('--alertmanager-url', '-a', help='Alertmanager URL')
    parser.add_argument('--timeout', '-t', type=int, default=10, help='Request timeout in seconds')
    parser.add_argument('--json', '-j', action='store_true', help='JSON output')
    parser.add_argument('--markdown', '-m', action='store_true', help='Markdown output')
    parser.add_argument('--verbose', '-v', action='store_true', help='Verbose output')
    parser.add_argument('--no-color', action='store_true', help='Disable colored output')
    
    subparsers = parser.add_subparsers(dest='command', help='Command')
    
    # status command (default)
    status_parser = subparsers.add_parser('status', help='Show current alert status')
    status_parser.add_argument('--severity', '-s', help='Filter by severity (comma-separated)')
    status_parser.add_argument('--state', help='Filter by state (firing,pending,silenced)')
    status_parser.set_defaults(func=cmd_status)
    
    # firing command
    firing_parser = subparsers.add_parser('firing', help='Show only firing alerts')
    firing_parser.set_defaults(func=cmd_firing)
    
    # rules command
    rules_parser = subparsers.add_parser('rules', help='Show alerting rules')
    rules_parser.set_defaults(func=cmd_rules)
    
    # watch command
    watch_parser = subparsers.add_parser('watch', help='Watch alerts continuously')
    watch_parser.add_argument('--interval', '-i', type=int, default=30, help='Refresh interval in seconds')
    watch_parser.add_argument('--severity', '-s', help='Filter by severity')
    watch_parser.add_argument('--state', help='Filter by state')
    watch_parser.set_defaults(func=cmd_watch)
    
    # init command
    init_parser = subparsers.add_parser('init', help='Create config file')
    init_parser.set_defaults(func=cmd_init)
    
    # test command
    test_parser = subparsers.add_parser('test', help='Test connectivity')
    test_parser.set_defaults(func=cmd_test)
    
    args = parser.parse_args()
    
    if args.no_color:
        Colors.disable()
    
    # Default to status command
    if not args.command:
        args.command = 'status'
        args.severity = None
        args.state = None
        args.func = cmd_status
    
    try:
        exit_code = args.func(args)
        sys.exit(exit_code)
    except KeyboardInterrupt:
        print(f"\n{Colors.YELLOW}Interrupted{Colors.RESET}")
        sys.exit(130)
    except Exception as e:
        print(f"{Colors.RED}Error: {e}{Colors.RESET}", file=sys.stderr)
        sys.exit(3)


if __name__ == '__main__':
    main()
