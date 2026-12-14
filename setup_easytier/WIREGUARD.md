Run `./setup configure easytier --recipe configure-wireguard --apply` after installing the EasyTier
home gateway. It enables the UDP portal, selects the local exit gateway, and
exports one iPhone tunnel under ~/.local/state/easytier-home/Home-EasyTier.conf
with owner-only permissions. A configuration change creates a private backup on
the VM. Reruns reuse the portal. The profile contains a private key.

AirDrop the file and import it using WireGuard → Add a tunnel → Create from file
or archive. Disconnect other VPNs during testing. The default endpoint is the
VM's LAN address. Test for a recent handshake on home Wi-Fi. For remote use,
provide an existing reachable UDP forward to the portal on VM port 11013:

    ./setup configure easytier --recipe configure-wireguard --apply -- --endpoint vpn.example.net:11013

Reimport the updated profile. A home router behind ISP NAT requires an upstream
mapping or a public UDP relay with an outbound path from home. EasyTier public
peer discovery does not publish the WireGuard listener. Verify a handshake on
cellular, open HA and LuCI, and compare public IPs using the same service at
home and on the phone. IPv4 internet exits through home. IPv6 is included in
the tunnel routes to avoid selecting cellular IPv6; the IPv4 portal does not
provide working IPv6 internet.
