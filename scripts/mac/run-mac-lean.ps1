# Copies mac-lean.sh to the MacBook Pro and runs it (you type the Mac password once for sudo).
param([Parameter(Mandatory)][string]$HostName, [Parameter(Mandatory)][string]$User)  # the scan computer
scp -q (Join-Path $PSScriptRoot 'mac-lean.sh') "${User}@${HostName}:camry/mac-lean.sh"
ssh -t "$User@$HostName" 'bash ~/camry/mac-lean.sh'
