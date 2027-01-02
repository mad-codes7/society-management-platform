$ErrorActionPreference = "Stop"
Push-Location (Resolve-Path "$PSScriptRoot/../..")
try {
  if (!(Test-Path backend/.venv/Scripts/python.exe)) { throw "Set up backend/.venv with Python 3.12 first." }
  docker compose up -d db
  if ($LASTEXITCODE) { throw "Start Docker Desktop and retry." }
  for ($i=0; $i -lt 45; $i++) {
    docker compose exec -T db pg_isready -q -U society_admin -d society_management_demo
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Seconds 1
  }
  if ($i -eq 45) { throw "PostgreSQL did not become ready. Check docker compose logs db." }
  & .\backend\.venv\Scripts\python.exe "$PSScriptRoot/scripts/demo.py" --setup
  if ($LASTEXITCODE) { throw "Setup failed. See the preceding error." }
} finally { Pop-Location }
