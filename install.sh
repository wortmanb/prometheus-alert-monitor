#!/bin/bash
# Install prometheus-alert-monitor CLI

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${HOME}/bin"

# Create bin directory if needed
mkdir -p "$BIN_DIR"

# Make executable
chmod +x "$SCRIPT_DIR/prometheus_alert_monitor.py"

# Create symlink
ln -sf "$SCRIPT_DIR/prometheus_alert_monitor.py" "$BIN_DIR/prom-alerts"

echo "✓ Installed: $BIN_DIR/prom-alerts"
echo ""
echo "Usage:"
echo "  prom-alerts              # Show current alerts"
echo "  prom-alerts firing       # Show only firing alerts"
echo "  prom-alerts watch        # Continuous monitoring"
echo "  prom-alerts rules        # Show alerting rules"
echo "  prom-alerts init         # Create config file"
echo "  prom-alerts test         # Test connectivity"
echo ""
echo "Configure Prometheus URL:"
echo "  prom-alerts init"
echo "  # Edit ~/.config/prometheus-alert-monitor/config.json"
echo ""
echo "Or use environment variables:"
echo "  export PROMETHEUS_URL=http://prometheus.example.com:9090"
echo "  export ALERTMANAGER_URL=http://alertmanager.example.com:9093"
