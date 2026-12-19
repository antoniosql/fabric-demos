<#
.SYNOPSIS
  Registra en Microsoft Entra la aplicación con la que Claude inicia sesión en el Data Agent de Fabric.

.DESCRIPTION
  Crea (o completa, si ya existe) una aplicación de un solo inquilino con:
    - la URI de redirección web de Claude
    - el permiso delegado DataAgent.Execute.All de Power BI Service
    - su entidad de servicio, necesaria para dar el consentimiento de administrador

  Se puede repetir: no duplica la aplicación ni quita las URI o permisos que ya tuviera.
  NO concede el consentimiento ni crea el secreto: al terminar imprime los comandos para hacerlo.

  Requisitos: Azure CLI con `az login` en el tenant de Fabric y permiso para registrar aplicaciones.
  Para borrarla: az ad app delete --id <ID de cliente>

.EXAMPLE
  .\scripts\register_claude_app.ps1 -WhatIf
  Ensayo: comprueba el login y el permiso, y dice qué haría sin cambiar nada.

.EXAMPLE
  .\scripts\register_claude_app.ps1

.EXAMPLE
  .\scripts\register_claude_app.ps1 -Permission DataAgent.Execute.All, Item.Read.All, Item.Execute.All
  Añade más permisos delegados de Power BI Service, por si el agente devuelve 401 o 403.
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$DisplayName = 'Claude - Fabric Data Agent',
    [string]$RedirectUri = 'https://claude.ai/api/mcp/auth_callback',
    [string[]]$Permission = @('DataAgent.Execute.All'),
    # Por defecto, FABRIC_TENANT_ID del .env; si está vacío, el tenant de `az login`.
    [string]$TenantId
)

$ErrorActionPreference = 'Stop'
$PowerBIServiceAppId = '00000009-0000-0000-c000-000000000000'

function Invoke-AzJson {
    # Ejecuta az, se detiene si falla y devuelve la salida JSON como objetos.
    $out = & az @args --only-show-errors --output json
    if ($LASTEXITCODE -ne 0) { throw "Ha fallado: az $($args -join ' ')" }
    if ($out) { return (($out -join "`n") | ConvertFrom-Json) }
}

if (-not (Get-Command az -ErrorAction SilentlyContinue)) { throw 'No encuentro Azure CLI (az) en el PATH.' }

# --- Tenant: evita crear la aplicación en un directorio equivocado
if (-not $TenantId) {
    $envFile = Join-Path (Split-Path $PSScriptRoot -Parent) '.env'
    if (Test-Path $envFile) {
        $line = Get-Content $envFile -Encoding UTF8 | Where-Object { $_ -match '^\s*FABRIC_TENANT_ID\s*=' } | Select-Object -First 1
        if ($line) { $TenantId = (($line -split '=', 2)[1] -replace '\s+#.*$', '').Trim().Trim('"', "'") }
    }
}
$account = Invoke-AzJson account show
if ($TenantId -and $account.tenantId -ne $TenantId) {
    throw "az está conectado al tenant $($account.tenantId), no a $TenantId. Ejecuta: az login --tenant $TenantId"
}
Write-Host "Tenant: $($account.tenantId)"

# --- Permisos: se buscan por nombre para no fijar sus ID en el código
$powerBI = Invoke-AzJson ad sp show --id $PowerBIServiceAppId
$scopes = foreach ($name in $Permission) {
    $scope = $powerBI.oauth2PermissionScopes | Where-Object { $_.value -eq $name -and $_.isEnabled }
    if (-not $scope) { throw "Power BI Service no ofrece el permiso delegado '$name' en este tenant." }
    $scope
}
Write-Host "Permisos delegados: $($Permission -join ', ')"

# --- Aplicación (az filtra por prefijo, así que aquí se exige el nombre exacto)
$found = @(Invoke-AzJson ad app list --display-name $DisplayName | Where-Object { $_.displayName -eq $DisplayName })
if ($found.Count -gt 1) { throw "Hay $($found.Count) aplicaciones llamadas '$DisplayName'. Usa otro -DisplayName." }

if ($found.Count -eq 0) {
    if (-not $PSCmdlet.ShouldProcess($DisplayName, "Crear la aplicación con la URI $RedirectUri")) { return }

    $access = @{
        resourceAppId  = $PowerBIServiceAppId
        resourceAccess = @($scopes | ForEach-Object { @{ id = $_.id; type = 'Scope' } })
    }
    # En un fichero, porque PowerShell 5.1 pierde las comillas del JSON al pasarlo como argumento.
    $accessFile = [IO.Path]::GetTempFileName()
    try {
        [IO.File]::WriteAllText($accessFile, (ConvertTo-Json -InputObject @($access) -Depth 5))
        $app = Invoke-AzJson ad app create --display-name $DisplayName --sign-in-audience AzureADMyOrg `
            --web-redirect-uris $RedirectUri --required-resource-accesses "@$accessFile"
    }
    finally { Remove-Item $accessFile -WhatIf:$false }
    Write-Host "Aplicación creada: $($app.appId)"
}
else {
    $app = $found[0]
    Write-Host "La aplicación ya existe: $($app.appId)"

    $uris = @($app.web.redirectUris | Where-Object { $_ })
    if ($uris -cnotcontains $RedirectUri -and $PSCmdlet.ShouldProcess($DisplayName, "Añadir la URI $RedirectUri")) {
        $uris += $RedirectUri
        Invoke-AzJson ad app update --id $app.appId --web-redirect-uris @uris
        Write-Host 'URI de redirección añadida.'
    }

    $current = @($app.requiredResourceAccess | Where-Object { $_.resourceAppId -eq $PowerBIServiceAppId } |
            ForEach-Object { $_.resourceAccess } | ForEach-Object { $_.id })
    foreach ($scope in $scopes) {
        if ($current -notcontains $scope.id -and $PSCmdlet.ShouldProcess($DisplayName, "Añadir el permiso $($scope.value)")) {
            Invoke-AzJson ad app permission add --id $app.appId --api $PowerBIServiceAppId --api-permissions "$($scope.id)=Scope"
            Write-Host "Permiso añadido: $($scope.value)"
        }
    }
}

# --- Entidad de servicio (Entra puede tardar unos segundos en ver una aplicación recién creada)
$sp = @(Invoke-AzJson ad sp list --filter "appId eq '$($app.appId)'")
if ($sp.Count -eq 0 -and $PSCmdlet.ShouldProcess($DisplayName, 'Crear la entidad de servicio')) {
    for ($try = 1; ; $try++) {
        try { $null = Invoke-AzJson ad sp create --id $app.appId; break }
        catch { if ($try -ge 5) { throw }; Start-Sleep -Seconds 3 }
    }
    Write-Host 'Entidad de servicio creada.'
}

if ($WhatIfPreference) { return }

Write-Host @"

ID de cliente para Claude: $($app.appId)

Faltan dos pasos:

1. Consentimiento (necesita un administrador de Entra):
   az ad app permission admin-consent --id $($app.appId)

2. Secreto, que se copia al portapapeles sin mostrarse en pantalla y caduca en un año:
   az ad app credential reset --id $($app.appId) --append --display-name claude --years 1 --query password -o tsv | Set-Clipboard
"@
