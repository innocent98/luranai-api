#!/usr/bin/env bash
# Container egress allow-list and inbound lock for the QA VM. Runbook: docs/runbook/qa-service.md.
#
# WHY THIS EXISTS: ufw does NOT govern Docker. Container traffic and published ports go through the FORWARD chain
# (Docker's DOCKER-USER hook), not ufw's INPUT/OUTPUT, so `ufw default deny outgoing` leaves the worker's container
# free to reach the cloud metadata address and every private network. This script owns that hook for the QA subnet.
#
# What it enforces (chain LURAN-QA, jumped to first from DOCKER-USER):
#   * the worker container (172.30.0.10) may open TCP 443 only to the addresses in egress-allow.txt, and DNS to the
#     two configured resolvers. Everything else leaving the subnet is dropped and counted in the log.
#   * only API_HOSTS may open a new connection into the subnet (to the TLS front, port 443), whatever the interface.
#   * refuses to run with IPv6 enabled (these rules are IPv4 only) unless ALLOW_IPV6=1 is set in egress.conf.
#   * an allow-list entry that is a private, loopback, link-local (169.254/16: cloud metadata), CGNAT or multicast
#     address is REFUSED, so a bad DNS answer or a typo cannot open an internal door.
# It is idempotent and atomic (iptables-restore --noflush replaces the whole chain in one step, so there is no moment
# with the chain empty). If the allow-list resolves to nothing it keeps the rules already in place and exits 1.
#
# Usage:  sudo ./egress.sh            apply
#         DRY_RUN=1 ./egress.sh       print the rules, change nothing (works without root and without Docker)
set -euo pipefail

CONF="${CONF:-/etc/luran-qa/egress.conf}"
ALLOW="${ALLOW:-/etc/luran-qa/egress-allow.txt}"
DRY_RUN="${DRY_RUN:-0}"
CHAIN="LURAN-QA"
QA_IP="${QA_IP:-172.30.0.10}"
TLS_IP="${TLS_IP:-172.30.0.11}"

# shellcheck disable=SC1090
source "$CONF"
: "${QA_SUBNET:?QA_SUBNET missing}" "${API_HOSTS:?API_HOSTS missing}" "${DNS_SERVERS:?DNS_SERVERS missing}"

is_ipv4() { [[ "$1" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}(/[0-9]{1,2})?$ ]]; }

# 0 (true) when the address or network is NOT publicly routable. Checks the leading octets only, which is enough for
# the ranges that matter here (a CIDR is judged by its network address).
is_internal() {
  local ip="${1%%/*}" a b
  IFS=. read -r a b _ _ <<<"$ip"
  ((a == 0 || a == 10 || a == 127 || a >= 224)) && return 0
  ((a == 169 && b == 254)) && return 0
  ((a == 172 && b >= 16 && b <= 31)) && return 0
  ((a == 192 && b == 168)) && return 0
  ((a == 100 && b >= 64 && b <= 127)) && return 0
  ((a == 192 && b == 0)) && return 0
  ((a == 198 && (b == 18 || b == 19))) && return 0
  return 1
}

resolve() { # hostname -> its IPv4 addresses
  if is_ipv4 "$1"; then echo "$1"; return; fi
  getent ahostsv4 "$1" | awk '{print $1}' | sort -u
}

found=""
while IFS= read -r line; do
  line="${line%%#*}"; line="$(echo "$line" | tr -d '[:space:]')"
  [[ -z "$line" ]] && continue
  for ip in $(resolve "$line" || true); do
    if ! is_ipv4 "$ip" || is_internal "$ip"; then
      echo "egress.sh: REFUSING '$line' -> '$ip' (not a public IPv4 address)" >&2
      continue
    fi
    found+="$ip"$'\n'
  done
done <"$ALLOW"
allowed=()
while IFS= read -r ip; do [[ -n "$ip" ]] && allowed+=("$ip"); done < <(printf '%s' "$found" | sort -u)
if ((${#allowed[@]} == 0)); then
  echo "egress.sh: the allow-list resolved to no public address; leaving the current rules in place" >&2
  exit 1
fi

rules=$(
  echo "*filter"
  echo ":$CHAIN - [0:0]"
  # the TLS front reaching the worker (same bridge, but br_netfilter sends it through FORWARD). Deliberately NOT the
  # whole subnet: docker-proxy (IPv6, localhost) connects from the bridge gateway, which is inside the subnet, and
  # must not be waved through.
  echo "-A $CHAIN -s $TLS_IP -d $QA_IP -p tcp --dport 3120 -j ACCEPT"
  # replies, in both directions, for connections that were allowed to start
  echo "-A $CHAIN -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT"
  # new connections INTO the subnet: the API hosts to the TLS front only, from any interface; everything else is dropped
  # (no `-i`: a second NIC, a private network or a proxied connection gets no way in). Replies were accepted above.
  for host in $API_HOSTS; do
    echo "-A $CHAIN -s $host -d $TLS_IP -p tcp --dport 443 -j ACCEPT"
  done
  echo "-A $CHAIN -d $QA_SUBNET -j DROP"
  # the worker: DNS to the two resolvers, TCP 443 to the allow-list, nothing else
  for dns in $DNS_SERVERS; do
    echo "-A $CHAIN -s $QA_IP -d $dns -p udp --dport 53 -j ACCEPT"
    echo "-A $CHAIN -s $QA_IP -d $dns -p tcp --dport 53 -j ACCEPT"
  done
  for ip in "${allowed[@]}"; do
    echo "-A $CHAIN -s $QA_IP -d $ip -p tcp --dport 443 -j ACCEPT"
  done
  echo "-A $CHAIN -s $QA_SUBNET -m limit --limit 6/min -j LOG --log-prefix \"luran-qa-egress-drop: \""
  echo "-A $CHAIN -s $QA_SUBNET -j DROP"
  echo "-A $CHAIN -j RETURN"
  echo "COMMIT"
)

# These rules are IPv4 only. With IPv6 on, a published port is also reachable over IPv6 and none of this applies.
if [[ "$DRY_RUN" != "1" && "${ALLOW_IPV6:-0}" != "1" && "$(sysctl -n net.ipv6.conf.all.disable_ipv6 2>/dev/null || echo 0)" != "1" ]]; then
  echo "egress.sh: IPv6 is enabled on this host. Disable it (sysctl net.ipv6.conf.all.disable_ipv6=1) or set ALLOW_IPV6=1 in $CONF if the cloud firewall blocks all IPv6 inbound." >&2
  exit 3
fi

if [[ "$DRY_RUN" == "1" ]]; then
  echo "# iptables-restore --noflush <<'EOF'"; echo "$rules"; echo "EOF"
  echo "# iptables -C DOCKER-USER -j $CHAIN || iptables -I DOCKER-USER 1 -j $CHAIN"
  exit 0
fi

iptables -w -S DOCKER-USER >/dev/null 2>&1 || { echo "egress.sh: no DOCKER-USER chain: start docker first" >&2; exit 2; }
echo "$rules" | iptables-restore -w --noflush
iptables -w -C DOCKER-USER -j "$CHAIN" 2>/dev/null || iptables -w -I DOCKER-USER 1 -j "$CHAIN"
echo "egress.sh: applied ${#allowed[@]} allowed address(es): ${allowed[*]}"
