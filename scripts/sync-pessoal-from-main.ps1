# Traz commits da main para a branch pessoal (pessoal = main + seus extras).
$ErrorActionPreference = "Stop"
Set-Location (git rev-parse --show-toplevel)

$current = git branch --show-current
if ($current -ne "pessoal") {
    Write-Host "[sync] checkout pessoal (estava em $current)"
    git checkout pessoal
}

Write-Host "[sync] fetch origin…"
git fetch origin main pessoal

Write-Host "[sync] merge origin/main → pessoal…"
git merge origin/main -m "merge: main → pessoal"

Write-Host "[sync] OK. Revise com git log -5 e depois: git push origin pessoal"