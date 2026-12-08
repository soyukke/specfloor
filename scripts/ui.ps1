$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
try {
    Add-Type -Path (Join-Path $PSScriptRoot 'SpecfloorUi.cs') -ReferencedAssemblies @(
        'System.dll', 'System.Core.dll', 'System.Management.dll', 'System.Web.Extensions.dll', 'System.Windows.Forms.dll', 'System.Drawing.dll'
    )
    [SpecfloorUi]::Run($PSScriptRoot)
} catch {
    [void][Windows.Forms.MessageBox]::Show($_.Exception.GetBaseException().Message, 'specfloor')
    exit 1
}
