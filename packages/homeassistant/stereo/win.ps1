# Forced SSH command for switching the paired stereo speakers on Windows.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

if ($args.Count -ne 1 -or $args[0] -notmatch '^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$') {
    [Console]::Error.WriteLine("Expected a colon-separated Bluetooth address")
    exit 1
}

$action = $env:SSH_ORIGINAL_COMMAND
if ($action -notin @("status", "connect", "disconnect")) {
    [Console]::Error.WriteLine("Expected status, connect or disconnect")
    exit 1
}

$addr = [Convert]::ToUInt64($args[0].Replace(":", ""), 16)

$btCode = @"
using System;
using System.Runtime.InteropServices;
using System.Threading;

public static class HaStereoBt {
    [StructLayout(LayoutKind.Sequential)]
    public struct BLUETOOTH_FIND_RADIO_PARAMS { public uint dwSize; }

    [StructLayout(LayoutKind.Sequential)]
    public struct SYSTEMTIME { public ushort y, m, dw, d, h, min, s, ms; }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    public struct BLUETOOTH_DEVICE_INFO {
        public uint dwSize;
        public ulong Address;
        public uint ulClassofDevice;
        [MarshalAs(UnmanagedType.Bool)] public bool fConnected;
        [MarshalAs(UnmanagedType.Bool)] public bool fRemembered;
        [MarshalAs(UnmanagedType.Bool)] public bool fAuthenticated;
        public SYSTEMTIME stLastSeen;
        public SYSTEMTIME stLastUsed;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 248)] public string szName;
    }

    [DllImport("bthprops.cpl", SetLastError = true)]
    public static extern IntPtr BluetoothFindFirstRadio(ref BLUETOOTH_FIND_RADIO_PARAMS p, out IntPtr hRadio);

    [DllImport("bthprops.cpl", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static extern bool BluetoothFindRadioClose(IntPtr hFind);

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static extern bool CloseHandle(IntPtr hObject);

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static extern bool DeviceIoControl(
        IntPtr hDevice, uint dwIoControlCode, ref ulong lpInBuffer, uint nInBufferSize,
        IntPtr lpOutBuffer, uint nOutBufferSize, out uint lpBytesReturned, IntPtr lpOverlapped);

    [DllImport("bthprops.cpl", SetLastError = true)]
    public static extern uint BluetoothGetDeviceInfo(IntPtr hRadio, ref BLUETOOTH_DEVICE_INFO pbtdi);

    [DllImport("bthprops.cpl", SetLastError = true)]
    public static extern uint BluetoothSetServiceState(
        IntPtr hRadio, ref BLUETOOTH_DEVICE_INFO pbtdi, ref Guid pGuidService, uint dwServiceFlags);

    [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
    class MMDeviceEnumeratorComObject {}

    [Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IMMDeviceEnumerator {
        int EnumAudioEndpoints(int dataFlow, int dwStateMask, out IntPtr ppDevices);
        int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice ppEndpoint);
    }

    [Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IMMDevice {
        int Activate(ref Guid iid, int dwClsCtx, IntPtr pActivationParams, out IntPtr ppInterface);
        int OpenPropertyStore(int stgmAccess, out IPropertyStore ppProperties);
        int GetId([MarshalAs(UnmanagedType.LPWStr)] out string ppstrId);
    }

    [Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPropertyStore {
        int GetCount(out uint cProps);
        int GetAt(uint iProp, out PROPERTYKEY pkey);
        int GetValue(ref PROPERTYKEY key, out PROPVARIANT pv);
    }

    [StructLayout(LayoutKind.Sequential)] struct PROPERTYKEY { public Guid fmtid; public uint pid; }
    [StructLayout(LayoutKind.Sequential)] struct PROPVARIANT { public ushort vt, r1, r2, r3; public IntPtr p, p2; }

    static string DefaultOutputName() {
        var enumerator = (IMMDeviceEnumerator)new MMDeviceEnumeratorComObject();
        IMMDevice dev;
        if (enumerator.GetDefaultAudioEndpoint(0, 1, out dev) != 0 || dev == null) return "";
        IPropertyStore store;
        if (dev.OpenPropertyStore(0, out store) != 0 || store == null) return "";
        var key = new PROPERTYKEY { fmtid = new Guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), pid = 14 };
        PROPVARIANT pv;
        if (store.GetValue(ref key, out pv) != 0 || pv.p == IntPtr.Zero) return "";
        return Marshal.PtrToStringUni(pv.p) ?? "";
    }

    static bool WaitForAudio(string deviceName) {
        for (int i = 0; i < 16; i++) {
            string current = DefaultOutputName();
            if (!string.IsNullOrEmpty(current) &&
                ((!string.IsNullOrEmpty(deviceName) && current.IndexOf(deviceName, StringComparison.OrdinalIgnoreCase) >= 0) ||
                 current.IndexOf("Stereo", StringComparison.OrdinalIgnoreCase) >= 0)) {
                return true;
            }
            Thread.Sleep(400);
        }
        return false;
    }

    public static string Control(ulong addr, string action) {
        var rp = new BLUETOOTH_FIND_RADIO_PARAMS { dwSize = (uint)Marshal.SizeOf(typeof(BLUETOOTH_FIND_RADIO_PARAMS)) };
        IntPtr hRadio;
        IntPtr hFind = BluetoothFindFirstRadio(ref rp, out hRadio);
        if (hFind == IntPtr.Zero) throw new InvalidOperationException("No Bluetooth radio found.");
        try {
            var info = new BLUETOOTH_DEVICE_INFO {
                dwSize = (uint)Marshal.SizeOf(typeof(BLUETOOTH_DEVICE_INFO)),
                Address = addr
            };
            if (BluetoothGetDeviceInfo(hRadio, ref info) != 0 || !info.fRemembered) {
                throw new InvalidOperationException("Check speaker pairing on this Windows PC.");
            }
            if (action == "status") return info.fConnected ? "connected" : "disconnected";
            if (action == "disconnect") {
                if (!info.fConnected) return "disconnected";
                uint returned;
                // IOCTL_BTH_DISCONNECT_DEVICE drops A2DP and AVRCP without disabling the service driver.
                if (!DeviceIoControl(hRadio, 0x41000C, ref addr, 8, IntPtr.Zero, 0, out returned, IntPtr.Zero)) {
                    throw new InvalidOperationException("Bluetooth disconnect failed (error " + Marshal.GetLastWin32Error() + ").");
                }
                for (int i = 0; i < 27; i++) {
                    info.dwSize = (uint)Marshal.SizeOf(typeof(BLUETOOTH_DEVICE_INFO));
                    BluetoothGetDeviceInfo(hRadio, ref info);
                    if (!info.fConnected) return "disconnected";
                    Thread.Sleep(300);
                }
                throw new InvalidOperationException("Bluetooth did not disconnect.");
            }
            if (!info.fConnected) {
                var a2dp = new Guid("0000110b-0000-1000-8000-00805f9b34fb");
                uint sr = BluetoothSetServiceState(hRadio, ref info, ref a2dp, 1);
                if (sr == 87) {
                    // ERROR_INVALID_PARAMETER: service is already enabled; cycle off then on to trigger connect.
                    BluetoothSetServiceState(hRadio, ref info, ref a2dp, 0);
                    Thread.Sleep(1500);
                    info.dwSize = (uint)Marshal.SizeOf(typeof(BLUETOOTH_DEVICE_INFO));
                    sr = BluetoothSetServiceState(hRadio, ref info, ref a2dp, 1);
                }
                if (sr != 0) throw new InvalidOperationException("Bluetooth connect failed (error " + sr + ").");
                for (int i = 0; i < 24; i++) {
                    info.dwSize = (uint)Marshal.SizeOf(typeof(BLUETOOTH_DEVICE_INFO));
                    BluetoothGetDeviceInfo(hRadio, ref info);
                    if (info.fConnected) break;
                    Thread.Sleep(500);
                }
                if (!info.fConnected) throw new InvalidOperationException("Bluetooth did not connect.");
            }
            if (!WaitForAudio(info.szName)) {
                throw new InvalidOperationException("The stereo output did not become the default audio device.");
            }
            return "connected";
        } finally {
            CloseHandle(hRadio);
            BluetoothFindRadioClose(hFind);
        }
    }
}
"@

try {
    Add-Type -TypeDefinition $btCode
    [Console]::WriteLine([HaStereoBt]::Control($addr, $action))
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
