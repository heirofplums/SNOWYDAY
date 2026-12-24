using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyCompany("heirofplums")]
[assembly: AssemblyTitle("SNOWYDAY")]
[assembly: AssemblyProduct("SNOWYDAY")]

internal static class PortableLauncher
{
    [STAThread]
    static int Main(string[] args)
    {
        string profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "SNOWYDAY 2");
        bool selfTest = Array.IndexOf(args, "--self-test") >= 0;
        bool startupTest = Array.IndexOf(args, "--startup-test") >= 0;
        try
        {
            int profileArgument = Array.IndexOf(args, "--home");
            if (profileArgument >= 0) profile = Path.GetFullPath(args[profileArgument + 1]);
            Directory.CreateDirectory(profile);
            string runtime = Unpack(profile);
            var start = new ProcessStartInfo(Path.Combine(runtime, "electron", "SNOWYDAY.exe"));
            start.WorkingDirectory = runtime;
            start.UseShellExecute = false;
            start.EnvironmentVariables["SNOWYDAY_V2_HOME"] = profile;
            start.EnvironmentVariables.Remove("ELECTRON_RUN_AS_NODE");
            start.EnvironmentVariables.Remove("NODE_OPTIONS");
            if (selfTest) start.Arguments = "--self-test";
            else if (startupTest) start.Arguments = "--startup-test";
            using (var studio = Process.Start(start))
            {
                studio.WaitForExit();
                return studio.ExitCode;
            }
        }
        catch (Exception error)
        {
            File.WriteAllText(Path.Combine(profile, "startup-error.txt"), error.ToString());
            if (!selfTest && !startupTest)
                MessageBox.Show(error.Message, "SNOWYDAY", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    static string Unpack(string profile)
    {
        var assembly = Assembly.GetExecutingAssembly();
        string digest;
        using (var source = assembly.GetManifestResourceStream("snowyday.payload"))
        using (var sha = SHA256.Create())
            digest = BitConverter.ToString(sha.ComputeHash(source)).Replace("-", "").ToLowerInvariant();
        string runtime = Path.Combine(profile, "runtime", digest.Substring(0, 16));
        string complete = Path.Combine(runtime, ".complete");
        using (var gate = new Mutex(false, @"Local\SNOWYDAY-2-extract-" + digest))
        {
            try { gate.WaitOne(); }
            catch (AbandonedMutexException) { }
            try
            {
                if (File.Exists(complete)) return runtime;
                using (var source = assembly.GetManifestResourceStream("snowyday.payload"))
                using (var zip = new ZipArchive(source, ZipArchiveMode.Read))
                {
                    foreach (var entry in zip.Entries)
                    {
                        string destination = Path.GetFullPath(Path.Combine(runtime, entry.FullName));
                        if (!destination.StartsWith(runtime + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                            throw new InvalidDataException("Invalid package path");
                        Directory.CreateDirectory(Path.GetDirectoryName(destination));
                        using (var input = entry.Open())
                        using (var output = File.Create(destination))
                            input.CopyTo(output);
                    }
                }
                File.WriteAllText(complete, digest);
            }
            finally { gate.ReleaseMutex(); }
        }
        return runtime;
    }
}
