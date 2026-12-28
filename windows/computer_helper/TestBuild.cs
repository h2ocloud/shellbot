#if TESTBUILD
// Only in a build made with -Define TESTBUILD, for the end-to-end test (tests_computer_win_live.py): it answers its own windows, and only
// for the test's own program. The program people run is built without this file's code.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace ShellBotComputer
{
    static class TestBuild
    {
        /// SBC_TEST_SHOW=1: the windows open as they are, can be captured, and nothing answers them but a hand on the mouse.
        internal static readonly bool Show = Environment.GetEnvironmentVariable("SBC_TEST_SHOW") == "1";
        const string Target = "sbc-test-target.exe";
        // The test's Chrome runs with a profile in the temporary folder; another Chrome in front means a window of the person's own.
        static bool Ours(string app)
        {
            if (app == Target) return true;
            if (app != "chrome.exe") return false;
            IntPtr h = Machine.FrontWindow();
            return Native.TitleOf(h).StartsWith("SBC ", StringComparison.Ordinal) || Machine.FrontApp() == null || Machine.FrontApp().Id != "chrome.exe";
        }
        internal static bool Answers(Waiting w) { return !Show && (w.Kind == Kind.Request ? w.Apps.Count > 0 && w.Apps.All(a => a == Target || a == "chrome.exe") : Ours(w.Step.App)); }
        internal static Answer Session(Waiting w) { return new Answer { Allow = true, Live = true, FreeRun = w.Reason.Contains("free"), Background = w.Background, Minutes = 15 }; }
        /// A key with the Windows key would open something on the person's desktop: that question is left open, and ends with the session.
        internal static bool LeftOpen(Waiting w) { return w.Step.Keys != null && w.Step.Keys.Win; }
        internal static void Note(List<Line> lines) { File.WriteAllLines(Path.Combine(Path.GetTempPath(), "sbc-test-asked.txt"), lines.Select(l => l.Text).ToArray()); }
    }
}
#endif
