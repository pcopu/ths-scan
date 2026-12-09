# Reinstalls Apple's Command Line Tools on the 2015 MacBook Pro (needed for git, clang, linker).
# You type the Mac password once at the sudo prompt. Download is ~440 MB.
param([Parameter(Mandatory)][string]$HostName, [Parameter(Mandatory)][string]$User)  # the scan computer
scp -q (Join-Path $PSScriptRoot 'mac-devtools.sh') "${User}@${HostName}:camry/mac-devtools.sh"
ssh -t "$User@$HostName" 'bash ~/camry/mac-devtools.sh'
