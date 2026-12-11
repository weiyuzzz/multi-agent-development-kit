[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$ProjectPath
)

$ErrorActionPreference = "Stop"

$Source = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\skills\readme-design"))
$SkillFile = Join-Path $Source "SKILL.md"

if (-not (Test-Path -LiteralPath $SkillFile -PathType Leaf)) {
    throw "Canonical readme-design Skill not found: $SkillFile"
}

function Copy-ReadmeDesignSkill {
    param(
        [Parameter(Mandatory = $true)]
        [string]$SkillsRoot
    )

    $Destination = Join-Path $SkillsRoot "readme-design"
    New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    Copy-Item -Path (Join-Path $Source "*") -Destination $Destination -Recurse -Force
    Write-Host "Installed readme-design -> $Destination"
}

# Global installations: Codex and Claude Code.
Copy-ReadmeDesignSkill -SkillsRoot (Join-Path $HOME ".agents\skills")
Copy-ReadmeDesignSkill -SkillsRoot (Join-Path $HOME ".claude\skills")

# Optional project-local installations for repositories shared with other agents.
if ($ProjectPath) {
    if (-not (Test-Path -LiteralPath $ProjectPath -PathType Container)) {
        throw "Project directory does not exist: $ProjectPath"
    }

    $Project = (Resolve-Path -LiteralPath $ProjectPath).Path
    Copy-ReadmeDesignSkill -SkillsRoot (Join-Path $Project ".agents\skills")
    Copy-ReadmeDesignSkill -SkillsRoot (Join-Path $Project ".claude\skills")
}

Write-Host "Done. Restart or refresh your coding agent so it discovers the Skill."
