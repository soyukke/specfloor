using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

public sealed class SpecfloorHandle : SafeHandleZeroOrMinusOneIsInvalid {
    public SpecfloorHandle() : base(true) {}
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    protected override bool ReleaseHandle() { return CloseHandle(handle); }
}

public static class SpecfloorJob {
    [StructLayout(LayoutKind.Sequential)] struct ClientRect {
        public int Left, Top, Right, Bottom;
    }

    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr window, out ClientRect rect);

    public static bool Visible(IntPtr window) {
        return window != IntPtr.Zero && !IsIconic(window);
    }

    public static int[] ClientSize(IntPtr window) {
        if (!Visible(window)) return null;
        ClientRect rect;
        if (!GetClientRect(window, out rect)) return null;
        int width = rect.Right - rect.Left;
        int height = rect.Bottom - rect.Top;
        if (width <= 0 || height <= 0) return null;
        return new int[] { width, height };
    }
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)] struct AdapterDescription {
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string Name;
        public uint Vendor, Device, Subsystem, Revision;
        public UIntPtr DedicatedVideo, DedicatedSystem, SharedSystem;
        public uint LuidLow, LuidHigh, Flags;
    }

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int EnumAdapters(IntPtr factory, uint index, out IntPtr adapter);

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int GetAdapterDescription(IntPtr adapter, out AdapterDescription description);

    [DllImport("dxgi.dll")]
    static extern int CreateDXGIFactory1(ref Guid interfaceId, out IntPtr factory);

    static IntPtr Method(IntPtr instance, int index) {
        return Marshal.ReadIntPtr(Marshal.ReadIntPtr(instance), index * IntPtr.Size);
    }

    static bool DescribeAdapter(uint high, uint low, out AdapterDescription found) {
        found = new AdapterDescription();
        var id = new Guid("770aae78-f26f-4dba-a829-253c83d1b387");
        IntPtr factory;
        if (CreateDXGIFactory1(ref id, out factory) < 0) return false;
        try {
            var enumerate = (EnumAdapters)Marshal.GetDelegateForFunctionPointer(Method(factory, 12), typeof(EnumAdapters));
            for (uint i = 0; ; i++) {
                IntPtr adapter;
                if (enumerate(factory, i, out adapter) < 0) break;
                try {
                    var describe = (GetAdapterDescription)Marshal.GetDelegateForFunctionPointer(
                        Method(adapter, 10), typeof(GetAdapterDescription));
                    AdapterDescription data;
                    if (describe(adapter, out data) >= 0 && data.LuidLow == low && data.LuidHigh == high) {
                        found = data;
                        return true;
                    }
                } finally { Marshal.Release(adapter); }
            }
        } finally { Marshal.Release(factory); }
        return false;
    }

    public static string AdapterName(uint high, uint low) {
        AdapterDescription data;
        return DescribeAdapter(high, low, out data) ? data.Name.Trim() : null;
    }

    public static ulong AdapterVram(uint high, uint low) {
        AdapterDescription data;
        return DescribeAdapter(high, low, out data) ? data.DedicatedVideo.ToUInt64() : 0UL;
    }

    [StructLayout(LayoutKind.Sequential)] struct Basic {
        public long ProcessTime, JobTime;
        public uint Flags;
        public UIntPtr MinimumWorkingSet, MaximumWorkingSet;
        public uint ActiveProcessLimit;
        public UIntPtr Affinity;
        public uint Priority, Scheduling;
    }
    [StructLayout(LayoutKind.Sequential)] struct Extended {
        public Basic Basic;
        public ulong ReadOps, WriteOps, OtherOps, ReadBytes, WriteBytes, OtherBytes;
        public UIntPtr ProcessMemory, JobMemory, PeakProcess, PeakJob;
    }
    [StructLayout(LayoutKind.Sequential)] struct Rate {
        public uint Flags, CpuRate;
    }
    [StructLayout(LayoutKind.Sequential)] struct Startup {
        public int Size;
        public IntPtr Reserved, Desktop, Title;
        public int X, Y, XSize, YSize, XChars, YChars, Fill, Flags;
        public short ShowWindow, ReservedSize;
        public IntPtr Reserved2, Input, Output, Error;
    }
    [StructLayout(LayoutKind.Sequential)] struct StartupEx {
        public Startup Startup;
        public IntPtr Attributes;
    }
    [StructLayout(LayoutKind.Sequential)] struct Child {
        public IntPtr Process, Thread;
        public uint Pid, Tid;
    }
    [DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)] static extern SpecfloorHandle CreateJobObjectW(IntPtr attributes, IntPtr name);
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool SetInformationJobObject(SpecfloorHandle job, int kind, IntPtr info, int size);
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool QueryInformationJobObject(SpecfloorHandle job, int kind, IntPtr info, int size, out int returned);
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool GetProcessAffinityMask(IntPtr process, out UIntPtr mask, out UIntPtr system);
    [DllImport("kernel32.dll")] static extern IntPtr GetCurrentProcess();
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool InitializeProcThreadAttributeList(IntPtr list, int count, int flags, ref IntPtr size);
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool UpdateProcThreadAttribute(IntPtr list, uint flags, IntPtr key, IntPtr value, IntPtr size, IntPtr previous, IntPtr returned);
    [DllImport("kernel32.dll")] static extern void DeleteProcThreadAttributeList(IntPtr list);
    [DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)] static extern bool CreateProcessW(string image, StringBuilder command, IntPtr proc, IntPtr thread, bool inherit, uint flags, IntPtr env, string cwd, ref StartupEx startup, out Child child);
    [DllImport("kernel32.dll", SetLastError=true)] static extern uint ResumeThread(IntPtr thread);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)] static extern bool QueryFullProcessImageNameW(SpecfloorHandle process, uint flags, StringBuilder path, ref int length);
    [DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)] static extern uint GetLongPathNameW(string shortPath, StringBuilder longPath, uint buffer);
    [DllImport("kernel32.dll", SetLastError=true)] static extern SpecfloorHandle OpenProcess(uint access, bool inherit, uint pid);

    static void Check(bool ok) {
        if (!ok) throw new Win32Exception(Marshal.GetLastWin32Error());
    }

    static void Set<T>(SpecfloorHandle job, int kind, T info) where T : struct {
        int size = Marshal.SizeOf(typeof(T));
        IntPtr address = Marshal.AllocHGlobal(size);
        try {
            Marshal.StructureToPtr(info, address, false);
            Check(SetInformationJobObject(job, kind, address, size));
        } finally { Marshal.FreeHGlobal(address); }
    }

    public static SpecfloorHandle Open(int logicalProcessors, int percent) {
        SpecfloorHandle job = CreateJobObjectW(IntPtr.Zero, IntPtr.Zero);
        try {
            Check(!job.IsInvalid);
            var limits = new Extended();
            limits.Basic.Flags = 0x2000;
            if (logicalProcessors != 0) {
                UIntPtr available, system;
                Check(GetProcessAffinityMask(GetCurrentProcess(), out available, out system));
                ulong mask = 0;
                int remaining = logicalProcessors;
                for (int i = 0; i < IntPtr.Size * 8 && remaining != 0; i++) {
                    ulong bit = 1UL << i;
                    if ((available.ToUInt64() & bit) != 0) {
                        mask |= bit;
                        remaining--;
                    }
                }
                if (remaining != 0) throw new ArgumentException("Too few logical processors in the current processor group");
                limits.Basic.Flags |= 0x10;
                limits.Basic.Affinity = new UIntPtr(mask);
            }
            Set(job, 9, limits);
            if (percent != 0) Set(job, 15, new Rate { Flags = 5, CpuRate = (uint) percent * 100 });
            return job;
        } catch { job.Dispose(); throw; }
    }

    public static uint Launch(SpecfloorHandle job, string image, string cwd) {
        IntPtr size = IntPtr.Zero;
        InitializeProcThreadAttributeList(IntPtr.Zero, 1, 0, ref size);
        IntPtr list = Marshal.AllocHGlobal(size);
        IntPtr handle = IntPtr.Zero;
        bool initialized = false;
        try {
            Check(InitializeProcThreadAttributeList(list, 1, 0, ref size));
            initialized = true;
            handle = Marshal.AllocHGlobal(IntPtr.Size);
            Marshal.WriteIntPtr(handle, job.DangerousGetHandle());
            Check(UpdateProcThreadAttribute(list, 0, new IntPtr(0x2000d), handle, new IntPtr(IntPtr.Size), IntPtr.Zero, IntPtr.Zero));
            var startup = new StartupEx { Attributes = list };
            startup.Startup.Size = Marshal.SizeOf(typeof(StartupEx));
            Child child;
            Check(CreateProcessW(image, new StringBuilder("\"" + image + "\""), IntPtr.Zero, IntPtr.Zero, false, 0x80004, IntPtr.Zero, cwd, ref startup, out child));
            try {
                Check(ResumeThread(child.Thread) != uint.MaxValue);
                return child.Pid;
            } finally {
                CloseHandle(child.Thread);
                CloseHandle(child.Process);
            }
        } finally {
            if (initialized) DeleteProcThreadAttributeList(list);
            Marshal.FreeHGlobal(handle);
            Marshal.FreeHGlobal(list);
        }
    }

    public static uint[] Members(SpecfloorHandle job) {
        for (int capacity = 32; capacity <= 16384; capacity *= 2) {
            int size = 8 + capacity * IntPtr.Size;
            IntPtr buffer = Marshal.AllocHGlobal(size);
            try {
                int returned;
                if (QueryInformationJobObject(job, 3, buffer, size, out returned)) {
                    int count = Marshal.ReadInt32(buffer, 4);
                    var pids = new uint[count];
                    for (int i = 0; i < count; i++)
                        pids[i] = (uint) Marshal.ReadIntPtr(buffer, 8 + i * IntPtr.Size).ToInt64();
                    return pids;
                }
                if (Marshal.GetLastWin32Error() != 234) Check(false);
            } finally { Marshal.FreeHGlobal(buffer); }
        }
        throw new InvalidOperationException("Job contains too many processes");
    }

    public static string Image(uint pid) {
        using (var process = OpenProcess(0x1000, false, pid)) {
            Check(!process.IsInvalid);
            var path = new StringBuilder(32768);
            int length = path.Capacity;
            Check(QueryFullProcessImageNameW(process, 0, path, ref length));
            return LongPath(path.ToString());
        }
    }

    public static string LongPath(string path) {
        var buffer = new StringBuilder(32768);
        uint length = GetLongPathNameW(path, buffer, (uint)buffer.Capacity);
        return length > 0 && length < buffer.Capacity ? buffer.ToString() : path;
    }
}
