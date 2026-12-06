<#
cpu_yield.ps1 - keep the Feishu tab responsive while the machine is saturated by batch jobs (2026-12-06).

Finding (measured 2026-12-06, all 16 cores at 100 % from a lens-bench ZoomCam batch + CODE V engines):
Chrome puts the renderer of every tab in a window that is not in front at priority class IDLE. With the CPU saturated, the
Feishu tab's main thread stalled for 1-8 s at a time, so javascript_tool calls hit the 45 s timeout. Lowering the batch to
BelowNormal did NOT help (BelowNormal is still above Idle). Raising the renderer to Normal did: stalls went from up to
7.9 s to under 25 ms, with the batch left at Normal.

  powershell -NoProfile -ExecutionPolicy Bypass -File <keynote-mcp>\tools\cpu_yield.ps1 boost      # before pasting into Feishu
  powershell -NoProfile -ExecutionPolicy Bypass -File <keynote-mcp>\tools\cpu_yield.ps1 restore    # right after
  powershell -NoProfile -ExecutionPolicy Bypass -File <keynote-mcp>\tools\cpu_yield.ps1 status
  ... boost -Batch     # also lower the batch (zoomcam.js node + its bash loop, codevm / cvcommand) to BelowNormal

boost: every chrome.exe renderer at Idle / BelowNormal goes to Normal (idle background tabs use ~0 % CPU, so raising all of
them costs nothing and avoids having to find which renderer hosts the Feishu tab). restore puts each one back to what it
had, unless Chrome has changed it in the meantime. Nothing is stopped or killed; OpticStudio is never touched.
Safety net: boost starts a hidden timer that runs restore after -Minutes (default 15) unless a newer boost or a restore
came first.
#>
param(
    [Parameter(Position = 0)][ValidateSet('boost', 'restore', 'status')][string]$Action = 'status',
    [switch]$Batch,
    [int]$Minutes = 15,
    [string]$Token = ''
)
$ErrorActionPreference = 'Stop'
$State = Join-Path ([IO.Path]::GetTempPath()) 'keynote-mcp-cpu_yield.json'   # outside the repo

function Get-Targets {
    $all = @(Get-CimInstance Win32_Process)
    $byId = @{}
    foreach ($p in $all) { $byId[[int]$p.ProcessId] = $p }
    $hit = @{}
    foreach ($p in $all) {
        $cmd = [string]$p.CommandLine
        if ($p.Name -eq 'chrome.exe' -and $cmd -match '--type=renderer') { $hit[[int]$p.ProcessId] = 'chrome renderer' }
        elseif ($p.Name -eq 'node.exe' -and $cmd -match 'zoomcam\.js') {
            $hit[[int]$p.ProcessId] = 'batch'
            $q = $byId[[int]$p.ParentProcessId]                        # the bash / sh loop(s) above it
            while ($q -and ($q.Name -in @('bash.exe', 'sh.exe'))) { $hit[[int]$q.ProcessId] = 'batch'; $q = $byId[[int]$q.ParentProcessId] }
        }
        elseif ($p.Name -in @('codevm.exe', 'cvcommand.exe')) { $hit[[int]$p.ProcessId] = 'batch' }
    }
    foreach ($id in $hit.Keys) {
        try { $gp = Get-Process -Id $id; [pscustomobject]@{ Id = $id; Name = $gp.ProcessName; Role = $hit[$id]; Priority = [string]$gp.PriorityClass } } catch { }
    }
}

function Set-Prio($id, $prio) {
    try { (Get-Process -Id $id).PriorityClass = $prio; return $true } catch { Write-Output ("  ! {0}: {1}" -f $id, $_.Exception.Message); return $false }
}

switch ($Action) {
    'status' {
        Get-Targets | Group-Object Role, Priority | ForEach-Object { "{0,4} x {1}" -f $_.Count, $_.Name }
        if (Test-Path $State) { 'boosted since ' + (Get-Content -Raw $State | ConvertFrom-Json).at } else { 'not boosted' }
    }
    'boost' {
        $prev = @{}
        if (Test-Path $State) { foreach ($e in (Get-Content -Raw $State | ConvertFrom-Json).procs) { $prev[[int]$e.Id] = $e } }
        $procs = @()
        foreach ($t in Get-Targets) {
            $want = $null
            if ($t.Role -eq 'chrome renderer' -and $t.Priority -in @('Idle', 'BelowNormal')) { $want = 'Normal' }
            if ($t.Role -eq 'batch' -and $Batch -and $t.Priority -in @('Normal', 'AboveNormal', 'High')) { $want = 'BelowNormal' }
            if ($prev.ContainsKey($t.Id)) { $procs += $prev[$t.Id] }        # boosted twice: keep the first original
            if ($want -and (Set-Prio $t.Id $want)) {
                if (-not $prev.ContainsKey($t.Id)) { $procs += [pscustomobject]@{ Id = $t.Id; Role = $t.Role; Orig = $t.Priority; Set = $want } }
            }
        }
        $tok = [guid]::NewGuid().ToString('N')
        [pscustomobject]@{ token = $tok; at = (Get-Date).ToString('s'); procs = $procs } | ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 $State
        $arg = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command `"Start-Sleep -Seconds $($Minutes * 60); & '$PSCommandPath' restore -Token $tok`""
        Start-Process powershell -WindowStyle Hidden -ArgumentList $arg | Out-Null
        $r = @($procs | Where-Object Role -eq 'chrome renderer').Count; $b = @($procs | Where-Object Role -eq 'batch').Count
        Write-Output ("boosted {0} chrome renderer(s) to Normal, lowered {1} batch process(es); auto-restore in {2} min" -f $r, $b, $Minutes)
    }
    'restore' {
        if (-not (Test-Path $State)) { Write-Output 'nothing to restore'; break }
        $s = Get-Content -Raw $State | ConvertFrom-Json
        if ($Token -and $Token -ne $s.token) { Write-Output 'timer from an older boost: skipped'; break }
        $rec = @{}
        foreach ($e in $s.procs) { $rec[[int]$e.Id] = $e }
        $n = 0
        foreach ($t in Get-Targets) {
            if ($rec.ContainsKey($t.Id)) {
                $e = $rec[$t.Id]
                if ($t.Priority -eq $e.Set -and (Set-Prio $t.Id $e.Orig)) { $n++ }      # only if nobody changed it since
            }
            elseif ($t.Role -eq 'batch' -and $t.Priority -eq 'BelowNormal' -and $s.procs.Role -contains 'batch') {
                if (Set-Prio $t.Id 'Normal') { $n++ }                                 # new loop child that inherited BelowNormal
            }
        }
        Remove-Item $State
        Write-Output ("restored {0} process(es)" -f $n)
    }
}
