<#
Builds the Windows helper of "Operate this computer" (windows/computer_helper/*.cs) with what every Windows 10/11 has:
the .NET Framework's own C# compiler. Nothing is downloaded or installed, and no administrator rights are needed.

    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build_computer_helper.ps1 [-Out build\computer] [-NoTest]

The program finds ShellBot's folder from its own place (<folder>\build\computer), so the default place is the one to use.
#>
param([string]$Out = "build\computer", [switch]$NoTest, [string]$Define = "")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if (-not [IO.Path]::IsPathRooted($Out)) { $Out = Join-Path $root $Out }
$fw = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319"
$md = Join-Path $env:WINDIR "System32\WinMetadata"
$csc = Join-Path $fw "csc.exe"
if (-not (Test-Path $csc)) { Write-Host "The .NET Framework 4 compiler is missing: $csc"; exit 1 }
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("sbc-build-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tmp | Out-Null
try {
    # UI Automation's own description, turned into types the compiler can use (they are built into the program: no extra file)
    Add-Type -TypeDefinition @"
using System; using System.Reflection; using System.Runtime.InteropServices;
public class SbcSink : ITypeLibImporterNotifySink { public void ReportEvent(ImporterEventKind k, int c, string m) {} public Assembly ResolveRef(object t) { return null; } }
public static class SbcTlb {
  [DllImport("oleaut32.dll", CharSet = CharSet.Unicode, PreserveSig = false)] static extern void LoadTypeLibEx(string f, int k, [MarshalAs(UnmanagedType.Interface)] out object t);
  public static void Make(string source, string name) { object t; LoadTypeLibEx(source, 2, out t);
    new TypeLibConverter().ConvertTypeLibToAssembly(t, name, TypeLibImporterFlags.None, new SbcSink(), null, null, "Interop.UIA", null).Save(name); }
}
"@
    [Environment]::CurrentDirectory = $tmp
    [SbcTlb]::Make((Join-Path $env:WINDIR "System32\UIAutomationCore.dll"), "Interop.UIA.dll")
    $refs = "System.dll", "System.Core.dll", "System.Drawing.dll", "System.Windows.Forms.dll", "System.Web.Extensions.dll", "Microsoft.CSharp.dll", "System.Runtime.dll",
        "System.Runtime.WindowsRuntime.dll", "System.Runtime.InteropServices.WindowsRuntime.dll", "System.Threading.Tasks.dll" | ForEach-Object { "/r:" + (Join-Path $fw $_) }
    $refs += "Windows.Media", "Windows.Foundation", "Windows.Graphics", "Windows.Globalization", "Windows.Storage" | ForEach-Object { "/r:" + (Join-Path $md "$_.winmd") }
    $exe = Join-Path $tmp "ShellBotComputer.exe"
    $opts = @("/nologo", "/codepage:65001", "/target:winexe", "/platform:x64", "/optimize+", "/warnaserror-", "/out:$exe", "/link:$(Join-Path $tmp 'Interop.UIA.dll')")
    if ($Define) { $opts += "/define:$Define" }
    & $csc @opts @refs (Join-Path $root "windows\computer_helper\*.cs")
    if ($LASTEXITCODE -ne 0) { Write-Host "The build failed."; exit 1 }
    if (-not $NoTest) {
        $p = Start-Process -FilePath $exe -ArgumentList "--selftest" -Wait -PassThru -NoNewWindow -RedirectStandardOutput (Join-Path $tmp "test.txt")
        Get-Content (Join-Path $tmp "test.txt") -Encoding UTF8
        if ($p.ExitCode -ne 0) { Write-Host "The self-test failed: nothing was installed."; exit 1 }
    }
    New-Item -ItemType Directory -Force -Path $Out | Out-Null
    $to = Join-Path $Out "ShellBotComputer.exe"
    try { Copy-Item $exe $to -Force } catch { Write-Host "$to is in use: end the AI session and wait until the helper has closed (or quit ShellBot), then build again."; exit 1 }
    Write-Host "built $to"
} finally {
    [Environment]::CurrentDirectory = $root
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}
