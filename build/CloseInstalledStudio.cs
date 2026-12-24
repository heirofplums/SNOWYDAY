using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Threading;

internal static class CloseInstalledStudio
{
    // Only migrate links pointing to a known SNOWYDAY installation.
    static int CheckLink(string link, string expected)
    {
        if (!File.Exists(link)) return 1;
        try
        {
            Type shellType = Type.GetTypeFromProgID("WScript.Shell");
            object shell = Activator.CreateInstance(shellType);
            object shortcut = shellType.InvokeMember("CreateShortcut",
                System.Reflection.BindingFlags.InvokeMethod, null, shell, new object[] { link });
            string target = (string)shortcut.GetType().InvokeMember("TargetPath",
                System.Reflection.BindingFlags.GetProperty, null, shortcut, null);
            return String.Equals(target, expected, StringComparison.OrdinalIgnoreCase) ? 0 : 1;
        }
        catch (Exception) { return 1; }
    }

    static int Main(string[] args)
    {
        if (args.Length == 3 && args[0] == "--owns") return CheckLink(args[1], args[2]);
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
