$ErrorActionPreference = 'Stop'
$path = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($args[0]))
Invoke-Item -LiteralPath $path
