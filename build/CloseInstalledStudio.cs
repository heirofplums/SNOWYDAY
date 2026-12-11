using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Threading;

internal static class CloseInstalledStudio
{
    static int Main(string[] args)
    {
        if (args.Length != 1) return 1;
        string executable = Path.GetFullPath(args[0]);
        if (!File.Exists(executable)) return 0;

        var timer = Stopwatch.StartNew();
        do
        {
            bool running = false;
            foreach (var process in Process.GetProcessesByName(Path.GetFileNameWithoutExtension(executable)))
            {
                using (process)
                {
                    try
                    {
                        if (!String.Equals(process.MainModule.FileName, executable, StringComparison.OrdinalIgnoreCase))
                            continue;
                        running = true;
                        if (timer.ElapsedMilliseconds < 1000)
                            process.CloseMainWindow();
                    }
                    catch (Win32Exception) { /* Process exited or belongs to a different user. */ }
                    catch (InvalidOperationException) { /* Process exited during enumeration. */ }
                }
            }
            if (!running) return 0;
            Thread.Sleep(200);
        } while (timer.ElapsedMilliseconds < 8000);
        return 2;
    }
}
