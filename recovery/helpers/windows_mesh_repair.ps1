param([Parameter(Mandatory=$true)][string]$InputPath,[Parameter(Mandatory=$true)][string]$OutputPath)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Graphics.Printing3D.Printing3D3MFPackage,Windows.Graphics.Printing3D,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Printing3D.Printing3DModel,Windows.Graphics.Printing3D,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.IRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Storage.FileAccessMode,Windows.Storage,ContentType=WindowsRuntime]
$genericTask=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$actionTask=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and -not $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1
function AwaitOperation($Operation,[Type]$ResultType) { $task=$genericTask.MakeGenericMethod($ResultType).Invoke($null,@($Operation)); if(-not $task.Wait(60000)){ $Operation.Cancel();throw 'Windows repair operation timed out' }; return $task.Result }
function AwaitAction($Action) { $task=$actionTask.Invoke($null,@($Action));if(-not $task.Wait(60000)){ $Action.Cancel();throw 'Windows repair action timed out' };$null=$task.GetAwaiter().GetResult() }
$file=AwaitOperation ([Windows.Storage.StorageFile]::GetFileFromPathAsync((Resolve-Path -LiteralPath $InputPath).Path)) ([Windows.Storage.StorageFile])
$stream=AwaitOperation ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
try {
 $package=New-Object Windows.Graphics.Printing3D.Printing3D3MFPackage
 $model=AwaitOperation ($package.LoadModelFromPackageAsync($stream)) ([Windows.Graphics.Printing3D.Printing3DModel])
 Write-Output 'Loaded model'
 AwaitAction ($model.RepairAsync())
 Write-Output 'Repaired model'
 AwaitAction ($package.SaveModelToPackageAsync($model))
 $saved=$package.ModelPart
 $read=[System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($saved.GetInputStreamAt(0))
 $output=[System.IO.File]::Open([System.IO.Path]::GetFullPath($OutputPath),[System.IO.FileMode]::CreateNew)
 try {$read.CopyTo($output)} finally {$output.Dispose();$read.Dispose();$saved.Dispose()}
 Write-Output 'Saved repaired package'
} finally {$stream.Dispose()}
