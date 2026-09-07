param(
    [switch]$Start
)

$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

$Src = Join-Path $Root "src"
$separator = [IO.Path]::PathSeparator
if ([string]::IsNullOrWhiteSpace($env:PYTHONPATH)) {
    $env:PYTHONPATH = $Src
} else {
    $parts = @($env:PYTHONPATH -split [regex]::Escape([string]$separator))
    if ($parts -notcontains $Src) {
        $env:PYTHONPATH = $Src + $separator + $env:PYTHONPATH
    }
}

$script:PythonExe = $null
$script:ProjectConfig = $null
$script:LlmConfig = $null

function Read-JsonFile {
    param([Parameter(Mandatory=$true)][string]$Path)
    return Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
}

function Load-Configs {
    $script:ProjectConfig = Read-JsonFile (Join-Path $Root "project.json")
    $script:LlmConfig = Read-JsonFile (Join-Path $Root "config\llm_work.json")
}

function Resolve-Python {
    if ($script:PythonExe) {
        return $true
    }

    $candidates = @()
    $venvPython = Join-Path $Root ".venv\Scripts\python.exe"
    if (Test-Path -LiteralPath $venvPython) {
        $candidates += $venvPython
    }

    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCommand) {
        $candidates += $pythonCommand.Source
    }

    foreach ($candidate in $candidates) {
        try {
            $output = & $candidate -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')" 2>$null
            if ($LASTEXITCODE -ne 0 -or -not $output) {
                continue
            }
            $versionText = ([string](@($output)[0])).Trim()
            try {
                $version = [version]$versionText
            } catch {
                continue
            }
            if ($version -lt [version]"3.11.0") {
                continue
            }
            $script:PythonExe = $candidate
            return $true
        } catch {
            continue
        }
    }

    $script:PythonExe = $null
    return $false
}

function Invoke-ProjectPython {
    param(
        [Parameter(Mandatory=$true)][string[]]$Arguments,
        [switch]$Quiet
    )
    if (-not (Resolve-Python)) {
        Write-Host "[ERREUR] Python 3.11+ est introuvable." -ForegroundColor Red
        return 127
    }
    if ($Quiet) {
        & $script:PythonExe @Arguments *> $null
    } else {
        & $script:PythonExe @Arguments 2>&1 | Out-Host
    }
    return $LASTEXITCODE
}

function Get-GitInfo {
    $result = [ordered]@{
        available = $false
        repository = $false
        branch = "-"
        commit = "-"
        dirty = 0
    }
    $git = Get-Command git -ErrorAction SilentlyContinue
    if (-not $git) {
        return [pscustomobject]$result
    }
    $result.available = $true
    try {
        $inside = (& $git.Source -C $Root rev-parse --is-inside-work-tree 2>$null | Select-Object -First 1)
        if ($LASTEXITCODE -ne 0 -or $inside -ne "true") {
            return [pscustomobject]$result
        }
        $result.repository = $true
        $branch = (& $git.Source -C $Root rev-parse --abbrev-ref HEAD 2>$null | Select-Object -First 1)
        $commit = (& $git.Source -C $Root rev-parse --short HEAD 2>$null | Select-Object -First 1)
        $changes = @(& $git.Source -C $Root status --porcelain 2>$null)
        if ($branch) { $result.branch = $branch.Trim() }
        if ($commit) { $result.commit = $commit.Trim() }
        $result.dirty = $changes.Count
    } catch {}
    return [pscustomobject]$result
}

function Get-DistributionVersion {
    try {
        $manifest = Read-JsonFile (Join-Path $Root "MANIFEST.json")
        return [string]$manifest.distribution.version
    } catch {
        return "inconnue"
    }
}

function Get-ActiveEntityIds {
    Load-Configs
    return @($script:ProjectConfig.entities | Where-Object { $_.active -eq $true } | ForEach-Object { [string]$_.entity_id })
}

function Get-MissingEntityDatabases {
    Load-Configs
    $missing = New-Object System.Collections.Generic.List[string]
    foreach ($entry in @($script:ProjectConfig.entities | Where-Object { $_.active -eq $true })) {
        $configPath = Join-Path $Root ([string]$entry.config)
        if (-not (Test-Path -LiteralPath $configPath)) {
            $missing.Add("$($entry.entity_id) (configuration absente)")
            continue
        }
        $entityConfig = Read-JsonFile $configPath
        $database = [string]$entityConfig.database
        if ([IO.Path]::IsPathRooted($database)) {
            $dbPath = $database
        } else {
            $dbPath = Join-Path (Split-Path -Parent $configPath) $database
        }
        if (-not (Test-Path -LiteralPath $dbPath)) {
            $missing.Add([string]$entry.entity_id)
        }
    }
    return @($missing)
}

function Ensure-ProjectInitialized {
    $missing = @(Get-MissingEntityDatabases)
    if ($missing.Count -gt 0) {
        Write-Host "[Projet C] Initialisation requise pour : $($missing -join ', ')" -ForegroundColor Yellow
        $code = Invoke-ProjectPython -Arguments @("-m", "project_runtime", "--project", "project.json", "init")
        if ($code -ne 0) {
            Write-Host "[ERREUR] L'initialisation de Projet C a échoué." -ForegroundColor Red
            return $false
        }
    }

    $statusCode = Invoke-ProjectPython -Arguments @("-m", "project_runtime", "--project", "project.json", "status") -Quiet
    if ($statusCode -ne 0) {
        Write-Host "[ERREUR] Les données existent mais le runtime ne peut pas les ouvrir proprement." -ForegroundColor Red
        Write-Host "Diagnostic détaillé :" -ForegroundColor Yellow
        Invoke-ProjectPython -Arguments @("-m", "project_runtime", "--project", "project.json", "status") | Out-Null
        return $false
    }
    return $true
}

function Get-OllamaTags {
    Load-Configs
    $base = ([string]$script:LlmConfig.ollama_url).TrimEnd('/')
    try {
        return Invoke-RestMethod -Uri ($base + "/api/tags") -Method Get -TimeoutSec 3
    } catch {
        return $null
    }
}

function Ensure-OllamaRunning {
    $tags = Get-OllamaTags
    if ($tags) {
        return $true
    }

    $ollama = Get-Command ollama -ErrorAction SilentlyContinue
    if (-not $ollama) {
        Write-Host "[ERREUR] Ollama n'est pas installé ou n'est pas dans PATH." -ForegroundColor Red
        Write-Host "Utilise l'option de préparation pour l'installer/configurer." -ForegroundColor Yellow
        return $false
    }

    Write-Host "[Projet C] Ollama ne répond pas. Tentative de démarrage..." -ForegroundColor Yellow
    try {
        Start-Process -FilePath $ollama.Source -ArgumentList @("serve") -WindowStyle Minimized | Out-Null
    } catch {
        Write-Host "[ERREUR] Impossible de démarrer Ollama : $($_.Exception.Message)" -ForegroundColor Red
        return $false
    }

    for ($i = 0; $i -lt 24; $i++) {
        Start-Sleep -Milliseconds 500
        $tags = Get-OllamaTags
        if ($tags) {
            return $true
        }
    }

    Write-Host "[ERREUR] Ollama ne répond toujours pas après 12 secondes." -ForegroundColor Red
    return $false
}

function Test-ConfiguredModelInstalled {
    $tags = Get-OllamaTags
    if (-not $tags) {
        return $false
    }
    Load-Configs
    $wanted = [string]$script:LlmConfig.model
    foreach ($item in @($tags.models)) {
        $names = @([string]$item.name, [string]$item.model)
        if ($names -contains $wanted) {
            return $true
        }
    }
    return $false
}

function Ensure-ConfiguredModel {
    Load-Configs
    $model = [string]$script:LlmConfig.model
    if (Test-ConfiguredModelInstalled) {
        return $true
    }

    $ollama = Get-Command ollama -ErrorAction SilentlyContinue
    if (-not $ollama) {
        return $false
    }

    Write-Host "[Projet C] Le modèle '$model' n'est pas installé." -ForegroundColor Yellow
    $answer = Read-Host "Le télécharger maintenant ? [O/n]"
    if ($answer -and $answer.Trim().ToLowerInvariant() -notin @("o", "oui", "y", "yes")) {
        return $false
    }

    & $ollama.Source pull $model
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[ERREUR] Le téléchargement du modèle a échoué." -ForegroundColor Red
        return $false
    }
    return (Test-ConfiguredModelInstalled)
}

function Test-ProjectImports {
    $code = Invoke-ProjectPython -Arguments @(
        "-c",
        "import causal_motor, codec_protocol, la_poste, llm_work, project_runtime, project_runtime.entity_service, project_schema, chat_cli, chat_ui; print('Imports Projet C : OK')"
    )
    return ($code -eq 0)
}

function Get-ExistingPythonService {
    param([Parameter(Mandatory=$true)][string]$Pattern)
    try {
        foreach ($item in @(Get-CimInstance Win32_Process -ErrorAction Stop)) {
            if (-not $item.CommandLine) {
                continue
            }
            if ($item.CommandLine -notmatch [regex]::Escape($Pattern)) {
                continue
            }
            try {
                return Get-Process -Id ([int]$item.ProcessId) -ErrorAction Stop
            } catch {}
        }
    } catch {}
    return $null
}

function Start-ManagedPythonService {
    param(
        [Parameter(Mandatory=$true)][string]$Name,
        [Parameter(Mandatory=$true)][string]$Pattern,
        [Parameter(Mandatory=$true)][string[]]$Arguments,
        [ValidateSet("Normal", "Minimized", "Hidden")][string]$WindowStyle = "Minimized",
        [int]$StartupDelayMs = 700
    )

    $existing = Get-ExistingPythonService -Pattern $Pattern
    if ($existing) {
        Write-Host "[Projet C] $Name déjà actif (PID $($existing.Id))." -ForegroundColor DarkGray
        return [pscustomobject]@{ Process = $existing; StartedHere = $false; Name = $Name }
    }

    if (-not (Resolve-Python)) {
        return $null
    }

    Write-Host "[Projet C] Démarrage : $Name..." -ForegroundColor Cyan
    try {
        $process = Start-Process -FilePath $script:PythonExe `
            -ArgumentList $Arguments `
            -WorkingDirectory $Root `
            -WindowStyle $WindowStyle `
            -PassThru
    } catch {
        Write-Host "[ERREUR] Impossible de démarrer $Name : $($_.Exception.Message)" -ForegroundColor Red
        return $null
    }

    Start-Sleep -Milliseconds $StartupDelayMs
    if ($process.HasExited) {
        Write-Host "[ERREUR] $Name s'est arrêté immédiatement (code $($process.ExitCode))." -ForegroundColor Red
        return $null
    }

    Write-Host "[Projet C] $Name actif (PID $($process.Id))." -ForegroundColor Green
    return [pscustomobject]@{ Process = $process; StartedHere = $true; Name = $Name }
}

function Stop-ManagedPythonService {
    param($Service)
    if (-not $Service -or -not $Service.StartedHere) {
        return
    }
    try {
        $pidToStop = [int]$Service.Process.Id
        if (Get-Process -Id $pidToStop -ErrorAction SilentlyContinue) {
            & taskkill.exe /PID $pidToStop /T /F *> $null
        }
    } catch {}
    Write-Host "[Projet C] $($Service.Name) arrêté." -ForegroundColor DarkGray
}

function Start-LaPosteService {
    return Start-ManagedPythonService `
        -Name "La Poste événementielle" `
        -Pattern "-m la_poste" `
        -Arguments @("-m", "la_poste", "--config", "config\la_poste.json", "run") `
        -WindowStyle "Minimized" `
        -StartupDelayMs 500
}

function Start-EntityService {
    return Start-ManagedPythonService `
        -Name "Vie causale des entités" `
        -Pattern "project_runtime.entity_service" `
        -Arguments @("-m", "project_runtime.entity_service", "--project", "project.json") `
        -WindowStyle "Minimized" `
        -StartupDelayMs 800
}

function Start-LlmWorker {
    return Start-ManagedPythonService `
        -Name "Codec LLM" `
        -Pattern "-m llm_work" `
        -Arguments @("-m", "llm_work", "--config", "config\llm_work.json", "--la-poste-config", "config\la_poste.json", "run") `
        -WindowStyle "Normal" `
        -StartupDelayMs 900
}

function Show-GitStatus {
    $git = Get-GitInfo
    Write-Host ""
    if (-not $git.available) {
        Write-Host "Git : non installé ou absent de PATH." -ForegroundColor Yellow
        return
    }
    if (-not $git.repository) {
        Write-Host "Git : ce dossier n'est pas encore un dépôt." -ForegroundColor Yellow
        return
    }
    Write-Host "Branche : $($git.branch)"
    Write-Host "Commit  : $($git.commit)"
    if ($git.dirty -eq 0) {
        Write-Host "État    : propre (working tree clean)" -ForegroundColor Green
    } else {
        Write-Host "État    : $($git.dirty) modification(s) non commitée(s)" -ForegroundColor Yellow
    }
    Write-Host ""
    $gitCommand = Get-Command git -ErrorAction SilentlyContinue
    if ($gitCommand) {
        & $gitCommand.Source -C $Root status --short
    }
}

function Show-Banner {
    Clear-Host
    Load-Configs
    $git = Get-GitInfo
    $version = Get-DistributionVersion
    $entities = @(Get-ActiveEntityIds)
    $model = [string]$script:LlmConfig.model

    Write-Host "==============================================" -ForegroundColor DarkCyan
    Write-Host "                  PROJET C" -ForegroundColor Cyan
    Write-Host "==============================================" -ForegroundColor DarkCyan
    Write-Host "Version        : $version"
    Write-Host "Entité(s)      : $($entities -join ', ')"
    Write-Host "LLM            : $model"
    if ($git.repository) {
        $state = if ($git.dirty -eq 0) { "clean" } else { "$($git.dirty) modif." }
        Write-Host "Git            : $($git.branch) @ $($git.commit) [$state]"
    } elseif ($git.available) {
        Write-Host "Git            : dossier non versionné" -ForegroundColor Yellow
    } else {
        Write-Host "Git            : indisponible" -ForegroundColor DarkGray
    }
    if (Resolve-Python) {
        $pyVersion = (& $script:PythonExe -c "import platform; print(platform.python_version())" 2>$null | Select-Object -First 1)
        Write-Host "Python         : $pyVersion"
    } else {
        Write-Host "Python         : introuvable (3.11+ requis)" -ForegroundColor Red
    }
    Write-Host "==============================================" -ForegroundColor DarkCyan
    Write-Host ""
}

function Run-Diagnostics {
    Show-Banner
    Write-Host "Diagnostic Projet C" -ForegroundColor Cyan
    Write-Host ""

    if (-not (Resolve-Python)) {
        Write-Host "[ECHEC] Python 3.11+ introuvable." -ForegroundColor Red
        return
    }
    Write-Host "[OK] Python : $script:PythonExe" -ForegroundColor Green

    if (-not (Test-ProjectImports)) {
        Write-Host "[ECHEC] Les modules Projet C ne s'importent pas." -ForegroundColor Red
        return
    }
    Write-Host "[OK] Modules Projet C" -ForegroundColor Green

    if (-not (Ensure-ProjectInitialized)) {
        return
    }
    Write-Host "[OK] Runtime / DB" -ForegroundColor Green

    if (-not (Ensure-OllamaRunning)) {
        return
    }
    Write-Host "[OK] Ollama" -ForegroundColor Green

    if (-not (Ensure-ConfiguredModel)) {
        Write-Host "[ECHEC] Modèle LLM indisponible." -ForegroundColor Red
        return
    }
    Write-Host "[OK] Modèle $($script:LlmConfig.model)" -ForegroundColor Green

    $check = Invoke-ProjectPython -Arguments @("-m", "llm_work", "--config", "config\llm_work.json", "check") -Quiet
    if ($check -eq 0) {
        Write-Host "[OK] Frontière llm_work" -ForegroundColor Green
    } else {
        Write-Host "[ECHEC] La vérification llm_work a échoué." -ForegroundColor Red
    }
}

function Launch-ProjectC {
    Show-Banner
    Write-Host "Préparation du lancement..." -ForegroundColor Cyan
    Write-Host ""

    if (-not (Resolve-Python)) {
        Write-Host "[ERREUR] Python 3.11+ est requis." -ForegroundColor Red
        return
    }
    if (-not (Test-ProjectImports)) {
        Write-Host "[ERREUR] Projet C ne peut pas être importé depuis ce dossier." -ForegroundColor Red
        return
    }
    if (-not (Ensure-ProjectInitialized)) {
        return
    }
    if (-not (Ensure-OllamaRunning)) {
        return
    }
    if (-not (Ensure-ConfiguredModel)) {
        return
    }

    $llmCheck = Invoke-ProjectPython -Arguments @("-m", "llm_work", "--config", "config\llm_work.json", "check") -Quiet
    if ($llmCheck -ne 0) {
        Write-Host "[ERREUR] llm_work ne valide pas Ollama / le modèle configuré." -ForegroundColor Red
        Invoke-ProjectPython -Arguments @("-m", "llm_work", "--config", "config\llm_work.json", "check") | Out-Null
        return
    }

    $poste = Start-LaPosteService
    if (-not $poste) {
        return
    }

    $entities = Start-EntityService
    if (-not $entities) {
        Stop-ManagedPythonService -Service $poste
        return
    }

    $worker = Start-LlmWorker
    if (-not $worker) {
        Stop-ManagedPythonService -Service $entities
        Stop-ManagedPythonService -Service $poste
        return
    }

    Write-Host ""
    Write-Host "[Projet C] Architecture active : services événementiels + vies causales continues." -ForegroundColor Green
    Write-Host "[Projet C] Ouverture du chat dans le navigateur." -ForegroundColor Green
    Write-Host "[Projet C] Le codec LLM tourne dans une autre fenêtre." -ForegroundColor DarkGray
    Write-Host "[Projet C] Ctrl+C dans cette fenêtre pour arrêter les services lancés ici." -ForegroundColor DarkGray
    Write-Host ""

    try {
        Invoke-ProjectPython -Arguments @("-m", "chat_ui", "--config", "config\chat_ui.json") | Out-Null
    } finally {
        Stop-ManagedPythonService -Service $worker
        Stop-ManagedPythonService -Service $entities
        Stop-ManagedPythonService -Service $poste
    }
}

function Initialize-ProjectC {
    Show-Banner
    if (-not (Resolve-Python)) {
        Write-Host "[ERREUR] Python 3.11+ est requis." -ForegroundColor Red
        return
    }
    Invoke-ProjectPython -Arguments @("-m", "project_runtime", "--project", "project.json", "init") | Out-Null
}

function Run-Tests {
    Show-Banner
    if (-not (Resolve-Python)) {
        Write-Host "[ERREUR] Python 3.11+ est requis." -ForegroundColor Red
        return
    }
    $pytestCheck = Invoke-ProjectPython -Arguments @("-c", "import pytest") -Quiet
    if ($pytestCheck -ne 0) {
        Write-Host "pytest n'est pas installé dans ce Python." -ForegroundColor Yellow
        Write-Host "Commande si tu veux l'installer :" -ForegroundColor DarkGray
        Write-Host ('  "' + $script:PythonExe + '" -m pip install pytest')
        return
    }
    Invoke-ProjectPython -Arguments @("-m", "pytest", "-q") | Out-Null
}

function Install-Or-PrepareOllama {
    Show-Banner
    $ollama = Get-Command ollama -ErrorAction SilentlyContinue
    if (-not $ollama) {
        Write-Host "Ollama n'est pas installé ou n'est pas dans PATH." -ForegroundColor Yellow
        $answer = Read-Host "Ouvrir la page officielle de téléchargement ? [O/n]"
        if (-not $answer -or $answer.Trim().ToLowerInvariant() -in @("o", "oui", "y", "yes")) {
            Start-Process "https://ollama.com/download/windows"
        }
        return
    }
    if (-not (Ensure-OllamaRunning)) {
        return
    }
    if (Ensure-ConfiguredModel) {
        Write-Host "[OK] Ollama et le modèle sont prêts." -ForegroundColor Green
    }
}

function Pause-Menu {
    Write-Host ""
    Read-Host "Entrée pour revenir au menu" | Out-Null
}

Load-Configs

if ($Start) {
    Launch-ProjectC
    exit $LASTEXITCODE
}

while ($true) {
    Show-Banner
    Write-Host "[1] Lancer Projet C" -ForegroundColor White
    Write-Host "[2] Diagnostic / préparation"
    Write-Host "[3] Initialiser / revalider les entités"
    Write-Host "[4] Lancer les tests"
    Write-Host "[5] État Git de cette version"
    Write-Host "[6] Installer / préparer Ollama"
    Write-Host "[0] Quitter"
    Write-Host ""

    $choice = Read-Host "Choix"
    switch ($choice.Trim()) {
        "1" { Launch-ProjectC; Pause-Menu }
        "2" { Run-Diagnostics; Pause-Menu }
        "3" { Initialize-ProjectC; Pause-Menu }
        "4" { Run-Tests; Pause-Menu }
        "5" { Show-Banner; Show-GitStatus; Pause-Menu }
        "6" { Install-Or-PrepareOllama; Pause-Menu }
        "0" { return }
        default { }
    }
}
