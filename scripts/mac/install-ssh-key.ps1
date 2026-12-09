# Installs this PC's SSH public key on the 2015 MacBook Pro so later logins need no password.
# You type the Mac password once when asked.
param([Parameter(Mandatory)][string]$HostName, [Parameter(Mandatory)][string]$User)  # the scan computer
$pub = Join-Path $env:USERPROFILE '.ssh\id_rsa.pub'
Get-Content $pub | ssh -o StrictHostKeyChecking=accept-new "$User@$HostName" "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys && echo KEY-INSTALLED"
