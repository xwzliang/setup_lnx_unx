# Tailscale home gateway on Proxmox

From a LAN machine with Python 3 and SSH access to Proxmox and the router, run:

```sh
./setup install tailscale --apply
```

The default Proxmox SSH alias is `pve`. The installer downloads the official
Debian 12 generic cloud image, verifies its published SHA-512 checksum, and
creates a guest named `tailscale-gateway` with one vCPU, 1 GiB RAM, an 8 GiB
disk on `local-lvm`, and automatic startup. It connects the guest to `vmbr0`,
installs your public SSH key for the `gateway` user, and locates the guest by
matching its MAC to the DHCP lease on ImmortalWrt. The matching private key
must be available to SSH. Use `./setup install tailscale --apply -- --help` for host, network and key overrides.
Reserve the VM name for this installer. Reruns reuse the same VM.

When creating a new gateway on the lab EPYC 9654, use
`./setup install tailscale --apply -- --affinity 56-63` to keep it on
one CCD outside the [Windows CPU set](../setup_proxmox/README.md#cpu-affinity).
Check CPU numbering before using this range on another host. Omit
`--affinity` on reruns to preserve the existing VM's settings.

Follow the sign-in link printed by Tailscale. In the [Machines
console](https://login.tailscale.com/admin/machines), open the gateway's route
settings, approve the LAN subnet and enable **Use as exit node**. Tailnet
access rules must permit your phone to reach the LAN destinations and use
the internet through an exit node. Route approval and access policy are separate.

On the phone, sign in to the same tailnet, switch to cellular, and select
**tailscale-gateway** in the exit-node picker. Open LuCI at
`http://192.168.5.1/cgi-bin/luci/` and Home Assistant at its usual LAN address.
To verify internet routing, compare the phone's public IPv4 with the guest's
using the same IP-check service (OpenClash can route different destinations
through different providers). Selecting **None** in the exit-node picker
returns general traffic to the phone's usual connection while the approved
subnet route remains available over Tailscale.

The guest uses Tailscale's default subnet masquerading. Its ordinary gateway
is ImmortalWrt. Existing router forwarding policy applies to its outbound
traffic under the VM's LAN address. The installer advertises IPv4 LAN access
and both exit routes. IPv6 internet requires a working IPv6 uplink at home.
