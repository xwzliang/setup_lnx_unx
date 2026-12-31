# Keep OMV mounted on macOS

Use this recipe on a Mac where the desktop user and OMV account have the same
short name. Install the Xcode Command Line Tools for Clang and the macOS SDK.
On the trusted LAN, use Finder's **Go → Connect to Server** to connect to
`smb://omv.local/omv` and save the login in Keychain. Run as that desktop user.

```sh
./setup configure samba --recipe omv-reconnect
./setup configure samba --recipe omv-reconnect --apply
```

The recipe builds a helper under
`~/Library/Application Support/com.setup-lnx-unx.omv-reconnect/` and registers
`~/Library/LaunchAgents/com.setup-lnx-unx.omv-reconnect.plist`. The agent checks
the mount table at login and once a minute while logged in and awake. If
`/Volumes/omv` is missing, it asks macOS NetFS to mount the share without a
dialog. It stores no password. It also recovers after an intentional eject.

During an outage, the share can be unavailable and applications may need to
reopen files. The helper leaves existing mounts, including stalled sessions,
to macOS. It never forces an unmount or removes a conflicting path. Check
`~/Library/Logs/omv-reconnect.log` for attempts, errors and recoveries.
If authentication fails, reconnect in Finder and update the saved login.

To stop reconnecting, preview and then remove the agent. This leaves the
current mount, Keychain login and log in place.

```sh
./setup remove samba --recipe remove-omv-reconnect
./setup remove samba --recipe remove-omv-reconnect --apply
```
