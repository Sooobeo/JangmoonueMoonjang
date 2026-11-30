param([Parameter(Mandatory=$true)][string]$InputPath,[Parameter(Mandatory=$true)][string]$OutputPath)
$ErrorActionPreference = 'Stop'
$word = $null
$document = $null
try {
  Write-Output 'Starting Word'
  $word = New-Object -ComObject Word.Application
  $word.Visible = $false
  $word.DisplayAlerts = 0
  Write-Output 'Opening document'
  $document = $word.Documents.OpenNoRepairDialog($InputPath, $false, $true, $false)
  Write-Output 'Exporting Word PDF'
  $document.ExportAsFixedFormat($OutputPath, 17, $false, 0, 0, 1, 1, 0, $true, $false, 0, $false, $true, $false)
  Write-Output 'PDF written'
  $document.Close(0)
  $document = $null
  $word.Quit()
  [System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($word) | Out-Null
  $word = $null
  Write-Output 'Word PDF export completed'
} finally {
  if ($null -ne $document) { $document.Close(0) }
  if ($null -ne $word) { $word.Quit(); [System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($word) | Out-Null }
}
