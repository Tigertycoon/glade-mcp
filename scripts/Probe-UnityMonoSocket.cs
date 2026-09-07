// Compile and run with the affected Unity installation's bundled Mono runtime.
// Uses an ephemeral loopback port; never attaches to an editor or a bridge.
using System;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Threading;
using GladeAgenticAI.Bridge;

public static class ProbeUnityMonoSocket
{
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetHandleInformation(IntPtr handle, out uint flags);

    [DllImport("ws2_32.dll", SetLastError = true)]
    private static extern int getsockname(IntPtr socket, byte[] address, ref int length);

    public static int Main(string[] args)
    {
        if (args.Length > 0 && args[0] == "child")
        {
            // Handle values can be recycled for an unrelated file in the child.
            // Identify the actual socket/port, not merely a valid handle value.
            var address = new byte[128];
            int length = address.Length;
            bool inherited = getsockname(new IntPtr(long.Parse(args[1])), address, ref length) == 0
                && ((address[2] << 8) | address[3]) == int.Parse(args[2]);
            Console.WriteLine("childHasListener=" + inherited);
            Console.Out.Flush();
            Console.ReadLine();
            return 0;
        }
        Run(false);
        for (int cycle = 0; cycle < 3; cycle++) Run(true);
        return 0;
    }

    private static void Run(bool protect)
    {
        var listener = new TcpListener(IPAddress.IPv6Any, 0);
        listener.Server.DualMode = true;
        if (protect) BridgeSocketLifecycle.PreventInheritance(listener.Server);
        uint flags;
        if (!GetHandleInformation(listener.Server.Handle, out flags))
            throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        Console.WriteLine("protected={0}; Mono={1}; socketInheritable={2}", protect, Type.GetType("Mono.Runtime") != null, (flags & 1) != 0);
        listener.Start();
        int port = ((IPEndPoint)listener.LocalEndpoint).Port;
        string runtime = Process.GetCurrentProcess().MainModule.FileName;
        string assembly = typeof(ProbeUnityMonoSocket).Assembly.Location;
        var child = Process.Start(new ProcessStartInfo(runtime,
            "\"" + assembly + "\" child " + listener.Server.Handle.ToInt64() + " " + port) {
            UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true
        });
        Console.WriteLine(child.StandardOutput.ReadLine());
        var accepting = new ManualResetEvent(false);
        var thread = new Thread(() => {
            accepting.Set();
            try { listener.AcceptTcpClient().Close(); } catch (SocketException) { } catch (ObjectDisposedException) { }
        }) { IsBackground = true };
        thread.Start();
        accepting.WaitOne();
        Thread.Sleep(100);
        listener.Stop();
        Console.WriteLine("acceptThreadStopped={0}", thread.Join(2000));
        var replacement = new TcpListener(IPAddress.IPv6Any, port);
        replacement.Server.DualMode = true;
        bool rebound = false;
        try { replacement.Start(); rebound = true; Console.WriteLine("rebind=ok (child still running)"); }
        catch (SocketException e) { Console.WriteLine("rebind={0} (child still running)", e.SocketErrorCode); }
        finally {
            replacement.Stop();
            child.StandardInput.WriteLine("exit");
            child.StandardInput.Flush();
            if (!child.WaitForExit(5000)) throw new Exception("Probe child did not exit");
            child.Dispose();
        }
        if (rebound != protect) throw new Exception("Unexpected socket inheritance/rebind behavior");
    }
}
