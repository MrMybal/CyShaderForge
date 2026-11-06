param([string]$AndroidDevice='', [string]$Output='')
& "$PSScriptRoot/demo.ps1" -Backend vulkan -ExecutionTarget android -AndroidDevice $AndroidDevice -Output $Output
if ($LASTEXITCODE) { throw 'Quest demonstration failed' }
