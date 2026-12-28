# Install OpenSCAD

# Asked for again when the server fails: a "502 Bad Gateway" and a connection
# nobody answered each used to fail the whole job before it ran a test. The
# waits double from a second, so the seven of them are some two minutes.
# "curl.exe" by its full name, because "curl" is Windows PowerShell's own
# Invoke-WebRequest, which retries nothing. And its exit code is looked at,
# because PowerShell goes on after a program that failed.
function Get-File($url, $file) {
  curl.exe --fail --silent --show-error --location --connect-timeout 30 --retry 7 --retry-all-errors --output $file $url
  if ($LASTEXITCODE -ne 0) {
    Write-Host "::error::$url could not be downloaded (curl exited with $LASTEXITCODE)"
    exit 1
  }
}

$release = "https://files.openscad.org/OpenSCAD-2021.01-x86-64.zip"
Get-File $release openscad.zip
Get-File "$release.sha256" openscad.zip.sha256
# certutil -hashfile openscad.zip SHA256 > computed.sha256
sha256sum openscad.zip | awk '{ print $1 }' > computed.sha256
if ((Get-Content openscad.zip.sha256 | awk '{ print $1 }') -ne (Get-Content computed.sha256)) {
  Write-Error "SHA256 checksum verification failed"
  exit 1
}
Expand-Archive -Force openscad.zip
Add-Content $env:GITHUB_PATH $env:GITHUB_WORKSPACE\openscad\openscad-2021.01
