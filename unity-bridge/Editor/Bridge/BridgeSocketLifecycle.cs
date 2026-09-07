using System;
using System.ComponentModel;
using System.Net.Sockets;
using System.Runtime.InteropServices;

namespace GladeAgenticAI.Bridge
{
    /// <summary>Keep bridge sockets out of compiler and import-worker children.</summary>
    internal static class BridgeSocketLifecycle
    {
        private const uint HandleFlagInherit = 1;

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool SetHandleInformation(IntPtr handle, uint mask, uint flags);

        internal static void PreventInheritance(Socket socket)
        {
            // Unity's Windows Mono creates inheritable Winsock handles. A compiler
            // child can otherwise keep a stopped listener alive across a domain
            // reload, leaving the next domain unable to bind until that child exits.
            // Apply before Listen and to accepted sockets as well. Do not use
            // ReuseAddress: another editor must never share this bridge's port.
            if (Environment.OSVersion.Platform == PlatformID.Win32NT &&
                !SetHandleInformation(socket.Handle, HandleFlagInherit, 0))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Cannot make bridge socket non-inheritable");
        }
    }
}
