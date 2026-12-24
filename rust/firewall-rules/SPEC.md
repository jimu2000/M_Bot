# Spec extracted
- oci/firewall.py: PROTOCOLS tcp=6 udp=17 icmp=1 all=all; ports 1-65535 min<=max;
  icmp type/code 0-255 no ports; all no ports/icmp; source CIDR normalize
  (bare IP /32|/128, host bits masked); description <=255 trimmed;
  stateless bool; require_ports=False only delete-matching all-ports;
  rule dict protocol/source/source-type=CIDR_BLOCK/is-stateless[/description]
  [/tcp-options|udp-options destination-port-range][/icmp-options];
  describe_rule Chinese summary; SHARED_GROUP_WARNING always.
- UFW: world single `ufw allow <port>/tcp` (existing); generalized
  range `<lo>:<hi>/<proto>`, restricted source
  `ufw allow proto <proto> from <cidr> to any port <ports>`; icmp/all -> null.
