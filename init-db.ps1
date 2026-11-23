param(
    [ValidateSet("swm", "swm_test")]
    [string]$Database = "swm_test"
)

$ErrorActionPreference = "Stop"
$psql = "C:\Program Files\PostgreSQL\18\bin\psql.exe"
$root = $PSScriptRoot

if (-not (Test-Path $psql)) {
    throw "psql.exe was not found."
}

function Run-SqlFile([string]$file) {
    Write-Host "Running $file on $Database..."
    & $psql -X -v ON_ERROR_STOP=1 -U postgres -d $Database -P pager=off -f (Join-Path $root $file)
    if ($LASTEXITCODE -ne 0) {
        throw "Failed: $file"
    }
}

$check = @"
SELECT count(*)
FROM information_schema.tables
WHERE table_schema = 'public'
AND table_name IN ('cities', 'weather_variables', 'ingestion_runs', 'weather_values');
"@

$count = & $psql -X -v ON_ERROR_STOP=1 -U postgres -d $Database -At -c $check

if ($LASTEXITCODE -ne 0) {
    throw "Could not inspect database."
}

$count = [int]($count | Select-Object -Last 1)

if ($count -eq 0) {
    Run-SqlFile "sql/001_schema.sql"
}
elseif ($count -eq 4) {
    Write-Host "All four tables exist. Skipping schema creation."
}
else {
    throw "Partial schema detected ($count/4 tables). Stopping safely."
}

Run-SqlFile "sql/002_seed_variables.sql"

if ($Database -eq "swm_test") {
    Run-SqlFile "sql/004_readonly_role.sql"
    Run-SqlFile "sql/005_database_roles.sql"
}
else {
    Run-SqlFile "sql/006_production_roles.sql"
}

Write-Host "Database initialization completed successfully."