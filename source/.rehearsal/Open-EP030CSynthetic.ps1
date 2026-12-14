param([Parameter(Mandatory)][ValidateSet('administrator','teacher','student')][string]$Role,[switch]$Verify,[switch]$ProfileDevelopment,[switch]$Manual)
$ErrorActionPreference='Stop'
if ($Manual -and ($Verify -or $ProfileDevelopment)) { throw 'Manual login is for the production demo only.' }
if ($ProfileDevelopment -and -not $Verify) { throw 'Profiler is available only for verification' }
$origin=if ($ProfileDevelopment) {'http://127.0.0.1:15362'}else{'http://127.0.0.1:15361'}
$env:EP030D_ORIGIN=$origin
$landing=Invoke-WebRequest -UseBasicParsing -Uri ($origin+'/login') -TimeoutSec 15
$probe=Invoke-WebRequest -UseBasicParsing -Uri ($origin+'/api/auth/csrf/') -SessionVariable reviewBootstrap -TimeoutSec 15
$cookieNames=@($reviewBootstrap.Cookies.GetCookies([uri]$origin) | ForEach-Object Name)
if ($landing.Content -notmatch '<title>EduPulse</title>' -or $probe.StatusCode -ne 200 -or $cookieNames -notcontains 'edupulse_ep030c_synthetic_csrf') {
  throw 'The isolated V3 review application is unavailable.'
}
Add-Type -AssemblyName System.Security
$file=Join-Path (Join-Path $env:LOCALAPPDATA 'EduPulse-V3-Standalone-Review') ($Role+'.dpapi')
$owner=[Security.Principal.WindowsIdentity]::GetCurrent().User
$rules=(Get-Acl -LiteralPath $file).GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])
if (-not $rules -or ($rules | Where-Object { $_.IdentityReference -ne $owner })) { throw 'Unexpected role bundle ACL.' }
$bytes=[Security.Cryptography.ProtectedData]::Unprotect(
  [IO.File]::ReadAllBytes($file),$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
try {
  if ($Manual) {
    Add-Type -AssemblyName System.Windows.Forms
    $account=[Text.Encoding]::UTF8.GetString($bytes) | ConvertFrom-Json
    try {
      [void][Windows.Forms.MessageBox]::Show(
        "Username: $($account.user)`nPassword: $($account.password)",
        "Synthetic Semester $Role login")
    } finally { Remove-Variable account }
    return
  }
  $option=if($Verify){'verify'}else{'open'}
  [Text.Encoding]::UTF8.GetString($bytes) | node (Join-Path $PSScriptRoot 'open-ep030c-synthetic.mjs') $Role $option
  exit $LASTEXITCODE
} finally { [Array]::Clear($bytes,0,$bytes.Length) }
