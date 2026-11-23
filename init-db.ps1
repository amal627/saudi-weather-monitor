param([ValidateSet('swm','swm_test','both')][string]$Database='both')
$ErrorActionPreference='Stop'
$root=$PSScriptRoot
$cfg=@{}
$envFile=Join-Path $root '.env.db'
if (!(Test-Path $envFile)) { throw 'Missing local .env.db' }
foreach($line in [IO.File]::ReadAllLines($envFile)) {
    if ($line.Trim() -match '^([^#=\s]+)=(.*)$') { $cfg[$Matches[1]]=$Matches[2] }
}
foreach($key in @('PGADMIN_USER','PGHOST','PGPORT','SWM_WRITER_PASSWORD','SWM_READER_PASSWORD')) {
    if (!$cfg[$key]) { throw "Missing .env.db setting: $key" }
}
$psql=(Get-Command psql -ErrorAction SilentlyContinue).Source
if (!$psql) { throw 'psql is not on PATH. Add the installed PostgreSQL bin folder to PATH.' }
$env:PGHOST=$cfg.PGHOST; $env:PGPORT=$cfg.PGPORT
$admin=$cfg.PGADMIN_USER
function SqlQuote([string]$value) { return "'"+$value.Replace("'","''")+"'" }
function Sql([string]$db,[string]$statement) {
    # Send SQL via stdin, never as a process argument. Never print SQL (contains passwords).
    $output=$statement | & $psql -X -q -A -t -P pager=off -v ON_ERROR_STOP=1 -U $admin -d $db 2>&1
    if ($LASTEXITCODE -ne 0) { throw "Database operation failed on $db. Details withheld to protect credentials. Check PostgreSQL logs locally." }
    return @($output)
}
function FileSql([string]$db,[string]$name) {
    $file=Join-Path $root $name
    if (!(Test-Path $file)) { throw "Missing SQL file: $name" }
    & $psql -X -q -v ON_ERROR_STOP=1 -U $admin -d $db -P pager=off -f $file
    if ($LASTEXITCODE -ne 0) { throw "SQL file failed: $name on $db" }
}
function EnsureDb([string]$name) {
    $found=Sql 'postgres' ('SELECT 1 FROM pg_database WHERE datname='+ (SqlQuote $name)+';')
    if ($found -notcontains '1') {
        [void](Sql 'postgres' ('CREATE DATABASE "'+$name+'";'))
        Write-Host "Created database $name"
    } else { Write-Host "Preserving existing database $name" }
}
function EnsureRole([string]$name,[string]$password) {
    if ($name -notin @('swm_writer','swm_reader')) { throw 'Invalid service role' }
    $n=SqlQuote $name; $pw=SqlQuote $password
    $statement=@'
DO $role$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = __NAME__) THEN
  EXECUTE format('CREATE ROLE %I LOGIN', __NAME__);
 END IF;
 EXECUTE format('ALTER ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT PASSWORD %L', __NAME__, __PASS__);
END
$role$;
'@
    $statement=$statement.Replace('__NAME__',$n).Replace('__PASS__',$pw)
    [void](Sql 'postgres' $statement)
    Write-Host "Configured login role $name"
}
$expected=@('cities_pkey','weather_variables_pkey','weather_variables_source_key_key','ingestion_runs_pkey','weather_values_pkey','weather_values_city_id_fkey','weather_values_variable_id_fkey','weather_values_first_seen_run_id_fkey','weather_values_last_seen_run_id_fkey','weather_values_last_changed_run_id_fkey','chk_valid_at_hour','chk_value_finite','chk_humidity_range')
function ValidateSchema([string]$db) {
    $names=Sql $db "SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE' AND table_name IN ('cities','weather_variables','ingestion_runs','weather_values') ORDER BY table_name;"
    if ($names.Count -eq 0) { FileSql $db 'sql/001_schema.sql' }
    elseif ($names.Count -ne 4) { throw "Partial schema in $db; refusing to modify" }
    $actual=Sql $db "SELECT conname FROM pg_constraint WHERE connamespace='public'::regnamespace AND contype IN ('p','f','u','c');"
    foreach($c in $expected) { if ($actual -notcontains $c) { throw "Missing constraint $c in $db" } }
    # Validate exact expected columns, not just table/constraint names.
    $columns=@{
      cities='city_id,name,latitude,longitude,timezone,country_code,feature_code,admin_region,source_record';
      weather_variables='variable_id,source_key,unit';
      ingestion_runs='run_id,kind,is_test,status,reference_hour,started_at,finished_at,published_at,code_revision,config_hash,config_snapshot,manifest_path,manifest,expected_cells,accepted_cells,rejected_cells,inserted_cells,changed_cells,unchanged_cells,error_details';
      weather_values='city_id,variable_id,valid_at,value,unit,retrieved_at,raw_path,raw_sha256,json_pointer,first_seen_run_id,last_seen_run_id,last_changed_run_id,first_seen_at,last_seen_at,last_changed_at'
    }
    $hasCityProvenance = $false
    foreach($table in $columns.Keys) {
        $actualCols=Sql $db "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='$table' ORDER BY ordinal_position;"
        $expectedCols=$columns[$table]
        if ($table -eq 'cities') {
            $extended = $expectedCols + ',geo_run_id,geo_retrieved_at,geo_raw_path,geo_raw_sha256'
            if (($actualCols -join ',') -eq $extended) {
                $hasCityProvenance = $true
                $expectedCols = $extended
            }
        }
        if (($actualCols -join ',') -ne $expectedCols) { throw "Schema column mismatch in $db.$table; refusing to modify" }
    }
    $hash=(Get-FileHash (Join-Path $root 'sql/001_schema.sql') -Algorithm SHA256).Hash.ToLowerInvariant()
    $hashSql=SqlQuote $hash
    $versionSql=@"
SET client_min_messages TO warning;
CREATE TABLE IF NOT EXISTS public.swm_schema_version (
 version integer PRIMARY KEY,
 schema_sha256 char(64) NOT NULL,
 installed_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO public.swm_schema_version(version,schema_sha256)
VALUES (1,$hashSql)
ON CONFLICT (version) DO NOTHING;
SELECT schema_sha256 FROM public.swm_schema_version WHERE version=1;
"@
    $saved=Sql $db $versionSql
    if ((@($saved) | Select-Object -Last 1).Trim() -ne $hash) { throw "Schema version/hash mismatch in $db; refusing to modify" }
    $versions = Sql $db 'SELECT version FROM public.swm_schema_version ORDER BY version;'
    $expectedVersions = if ($hasCityProvenance) { '1,2' } else { '1' }
    if (($versions -join ',') -ne $expectedVersions) { throw "Unexpected schema version rows in $db" }

    if ($hasCityProvenance) {
        $cityConstraints = Sql $db "SELECT conname FROM pg_constraint WHERE conrelid='public.cities'::regclass;"
        foreach ($constraint in @('cities_geo_run_id_fkey', 'cities_geo_provenance_complete')) {
            if ($cityConstraints -notcontains $constraint) { throw "Missing constraint $constraint in $db" }
        }
        $path = Join-Path $root 'sql/migrations/002_city_provenance.sql'
        $migration = [IO.File]::ReadAllText($path).Replace("`r`n", "`n").Replace("`r", "`n")
        $sha256 = [Security.Cryptography.SHA256]::Create()
        try {
            $digest = $sha256.ComputeHash([Text.Encoding]::UTF8.GetBytes($migration))
            $migrationHash = [BitConverter]::ToString($digest).Replace('-', '').ToLowerInvariant()
        } finally {
            $sha256.Dispose()
        }
        $installed = Sql $db 'SELECT schema_sha256 FROM public.swm_schema_version WHERE version=2;'
        if (($installed -join '') -ne $migrationHash) { throw "A03 migration hash mismatch in $db" }
    }
    $version = if ($hasCityProvenance) { 'v2' } else { 'v1' }
    Write-Host "Schema $version and constraints verified in $db"
}
function ConfigureGrants([string]$db) {
    # The schema and views belong to the bootstrap admin; grant only runtime privileges.
    $grants=@"
GRANT CONNECT ON DATABASE "$db" TO swm_writer,swm_reader;
REVOKE ALL ON SCHEMA public FROM swm_writer,swm_reader;
GRANT USAGE ON SCHEMA public TO swm_writer,swm_reader;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM swm_writer,swm_reader;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM swm_writer,swm_reader;
GRANT SELECT ON public.cities,public.weather_variables TO swm_writer;
GRANT SELECT,INSERT,UPDATE ON public.ingestion_runs,public.weather_values TO swm_writer;
GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO swm_writer;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO swm_reader;
"@
    [void](Sql $db $grants)
    Write-Host "Runtime privileges configured in $db"
}
# Avoid running legacy role SQL: it grants the wrong dashboard role and hardcodes postgres.
EnsureDb 'swm'; EnsureDb 'swm_test'
EnsureRole 'swm_writer' $cfg.SWM_WRITER_PASSWORD
EnsureRole 'swm_reader' $cfg.SWM_READER_PASSWORD
$targets=if($Database -eq 'both') {@('swm','swm_test')} else {@($Database)}
foreach($db in $targets) {
    ValidateSchema $db
    FileSql $db 'sql/002_seed_variables.sql'
    ConfigureGrants $db
}
Write-Host 'B02 initialization finished; existing data was not dropped.'
