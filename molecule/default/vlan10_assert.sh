#!/bin/sh
# Read-only topology guard for the lab scenario. mlab/driver should enforce the
# same rule before creating VMs; this guard stops DNS/package preparation if the
# attached topology differs.
set -eu

iface=$(ip -4 route | awk '/^default/ {for (i=1; i<=NF; i++) if ($i == "dev") {print $(i+1); exit}}')
test -n "$iface"
only_iface=$(ip -o link show | awk '$2 != "lo:" {sub(/:$/, "", $2); print $2; exit}')
count=$(ip -o link show | awk '$2 != "lo:" {n++} END {print n+0}')
test "$count" -eq 1
test "$iface" = "$only_iface"
if ! ip -details link show dev "$iface" | grep -Eq 'vlan.*id 10|id 10.*vlan'; then
  echo "Expected one non-loopback NIC on VLAN 10; default interface is $iface" >&2
  exit 1
fi
