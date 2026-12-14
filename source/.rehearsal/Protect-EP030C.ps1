param([Parameter(Mandatory)][ValidateSet('administrator','teacher','student')][string]$Role)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Security
$private=Join-Path $env:LOCALAPPDATA 'EduPulse-V3-Standalone-Review'
[IO.Directory]::CreateDirectory($private) | Out-Null
$owner=[Security.Principal.WindowsIdentity]::GetCurrent().User
$acl=[IO.Directory]::GetAccessControl($private,[Security.AccessControl.AccessControlSections]::Access)

$acl.SetAccessRuleProtection($true,$false)
$rule=[Security.AccessControl.FileSystemAccessRule]::new($owner,'FullControl','ContainerInherit,ObjectInherit','None','Allow')
$acl.AddAccessRule($rule)
[IO.Directory]::SetAccessControl($private,$acl)
$file=Join-Path $private ($Role+'.dpapi')
$bytes=[Text.Encoding]::UTF8.GetBytes([Console]::In.ReadToEnd())
try {
  $sealed=[Security.Cryptography.ProtectedData]::Protect($bytes,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
  [IO.File]::WriteAllBytes($file,$sealed)
} finally { [Array]::Clear($bytes,0,$bytes.Length) }
