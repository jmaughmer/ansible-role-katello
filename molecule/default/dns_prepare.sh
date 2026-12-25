#!/bin/sh
# Select a working resolver from the DHCP lease. RESOLV_CONF is overridable
# only for local mocked tests; the lab scenario uses /etc/resolv.conf.
set -eu

resolv_conf=${RESOLV_CONF:-/etc/resolv.conf}
iface=$(ip -4 route | awk '/^default/ {for (i=1; i<=NF; i++) if ($i == "dev") {print $(i+1); exit}}')
test -n "$iface"
gw=$(ip -4 route | awk '/^default via/ {print $3; exit}')
test -n "$gw"
backup=$(mktemp)
cp "$resolv_conf" "$backup"
restore() {
  cp "$backup" "$resolv_conf"
  rm -f "$backup"
}
trap restore 0
candidates=$(nmcli -t -f IP4.DNS device show "$iface" | cut -d: -f2)
for d in $candidates $gw; do
  [ -n "$d" ] || continue
  printf 'nameserver %s\n' "$d" > "$resolv_conf"
  if getent hosts mirrors.almalinux.org >/dev/null 2>&1; then
    trap - 0
    rm -f "$backup"
    exit 0
  fi
done
echo "No working DNS resolver for $iface (DHCP: $candidates; gateway: $gw)" >&2
exit 1
