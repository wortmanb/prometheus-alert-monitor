# Prometheus Alert Monitor

CLI tool for monitoring Prometheus and Alertmanager alerts from the command line. Perfect for daily homelab operations, CI/CD pipelines, and quick alert status checks.

## Features

- **🔍 Alert Status Overview:** See all firing, pending, and silenced alerts at a glance
- **📊 Severity Grouping:** Alerts grouped by critical, warning, info levels
- **🔇 Silence Management:** View active silences and their matchers
- **📋 Alerting Rules:** List all configured alerting rules
- **👁️ Watch Mode:** Continuous monitoring with auto-refresh
- **📤 Multiple Output Formats:** Terminal (colorized), JSON (scriptable), Markdown (reports)
- **🚦 CI/CD Friendly:** Exit codes (0=healthy, 1=warning, 2=critical, 3=error)
- **⚙️ Zero Dependencies:** Pure Python stdlib (~1,000 lines)

## Installation

```bash
./install.sh
```

This creates a `prom-alerts` symlink in `~/bin/`.

## Quick Start

```bash
# Show current alert status
prom-alerts

# Test connectivity first
prom-alerts test

# Create config file
prom-alerts init
# Edit ~/.config/prometheus-alert-monitor/config.json
```

## Configuration

### Config File

```json
{
  "prometheus_url": "http://prometheus.lab.thewortmans.org:9090",
  "alertmanager_url": "http://alertmanager.lab.thewortmans.org:9093",
  "timeout": 10
}
```

Location: `~/.config/prometheus-alert-monitor/config.json`

### Environment Variables

```bash
export PROMETHEUS_URL=http://prometheus.lab.thewortmans.org:9090
export ALERTMANAGER_URL=http://alertmanager.lab.thewortmans.org:9093
```

### CLI Options

```bash
prom-alerts -p http://prometheus:9090 -a http://alertmanager:9093
```

## Commands

### status (default)
Show current alert status with severity grouping:

```bash
prom-alerts                          # Default status view
prom-alerts status                   # Same as above
prom-alerts --severity critical      # Filter by severity
prom-alerts --state firing           # Filter by state
prom-alerts -v                       # Verbose (show labels)
```

### firing
Show only firing alerts:

```bash
prom-alerts firing
```

### rules
List all alerting rules:

```bash
prom-alerts rules
prom-alerts rules -v     # Show rule queries
prom-alerts rules --json # JSON output
```

### watch
Continuous monitoring mode:

```bash
prom-alerts watch              # Default 30s refresh
prom-alerts watch -i 10        # 10s refresh interval
prom-alerts watch --severity critical  # Only watch critical
```

### test
Test connectivity to Prometheus/Alertmanager:

```bash
prom-alerts test
```

### init
Create configuration file:

```bash
prom-alerts init
```

## Output Formats

### Terminal (default)
Color-coded output with severity indicators:

```
Prometheus Alert Status
============================================================

🔥 3 Firing | ⏳ 1 Pending | 🔇 2 Silenced

Active Alerts
----------------------------------------

  CRITICAL (2)
    🔥 HighMemoryUsage
       ns:kube-system, instance:node1
       Memory usage is above 90%
       Active for: 2h 15m

    🔥 DiskSpaceLow
       ns:monitoring, instance:prometheus-0
       Disk space below 10%
       Active for: 45m

  WARNING (1)
    ⏳ PodRestartingFrequently
       ns:default, instance:my-app-xyz
       Active for: 10m

============================================================
```

### JSON
Machine-readable output for scripting:

```bash
prom-alerts --json
```

```json
{
  "timestamp": "2026-03-22T07:00:00Z",
  "summary": {
    "firing": 3,
    "pending": 1,
    "silenced": 2,
    "total": 6
  },
  "alerts": [
    {
      "name": "HighMemoryUsage",
      "state": "firing",
      "severity": "critical",
      "summary": "Memory usage is above 90%",
      "instance": "node1",
      "namespace": "kube-system",
      "duration": "2h 15m"
    }
  ]
}
```

### Markdown
Documentation-ready reports:

```bash
prom-alerts --markdown > alert-report.md
```

## Exit Codes

| Code | Meaning |
|------|---------|
| 0 | No active alerts (healthy) |
| 1 | Warning-level alerts firing |
| 2 | Critical-level alerts firing |
| 3 | Error (connection failed, etc.) |

Use in CI/CD pipelines:

```bash
prom-alerts --state firing || echo "Alerts are firing!"
```

## Integration with Other Tools

### Morning Routine
```bash
# Quick homelab health check
prom-alerts && echo "All clear!" || echo "Check alerts!"
```

### Cron/Scheduled Jobs
```bash
# Alert on critical issues
prom-alerts --severity critical --state firing --json | jq '.alerts | length' 
```

### Pipeline Integration
```bash
# Fail pipeline if critical alerts
if ! prom-alerts --severity critical --state firing -q 2>/dev/null; then
    echo "Critical alerts detected!"
    exit 1
fi
```

### Combined with Other Monitors
```bash
# Full homelab status
echo "=== Alerts ===" && prom-alerts
echo "=== Pods ===" && kubectl get pods -A | grep -v Running
echo "=== Nodes ===" && kubectl get nodes
```

## Data Sources

The tool queries both APIs for comprehensive coverage:

1. **Prometheus `/api/v1/alerts`** - Active alerts from alerting rules
2. **Alertmanager `/api/v2/alerts`** - Alerts with silence status
3. **Alertmanager `/api/v2/silences`** - Active silences
4. **Prometheus `/api/v1/rules`** - Alerting rule definitions

Alerts are deduplicated by fingerprint when available from both sources.

## Requirements

- Python 3.8+
- Prometheus server
- Alertmanager (optional, for silence info)
- Network access to Prometheus/Alertmanager APIs

## Troubleshooting

### "Failed to connect"
1. Check URL is correct: `prom-alerts test`
2. Verify network access: `curl http://prometheus:9090/api/v1/status/config`
3. Check firewall rules if using NodePort or LoadBalancer

### "No alerts" but you know there are some
1. Check time filter - alerts might be resolved
2. Use `-v` for verbose output
3. Try `prom-alerts rules` to see if rules exist

### Kubernetes Setup
For in-cluster Prometheus:
```bash
# Port-forward for local access
kubectl port-forward svc/prometheus-server 9090:80 -n prometheus

# Or use NodePort
export PROMETHEUS_URL=http://node-ip:30090
```

## Similar Tools

This tool complements the homelab monitoring suite:
- `argocd-monitor` - ArgoCD application status
- `cronjob-monitor` - Kubernetes CronJob monitoring
- `pvc-usage-monitor` - PVC capacity tracking
- `k8s-events` - Kubernetes event analysis
- `uptime-tracker` - Service uptime monitoring

## License

MIT

## Version

v1.0 - Initial release
