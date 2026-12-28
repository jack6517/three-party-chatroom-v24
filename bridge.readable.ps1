# Windows UI Automation adapter. Only exact, owner-paired controls.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$stage = 'failed'
$code = 'CONTROLS'
function Result($kind,$message,$reason='') { @{kind=$kind; message=$message; code=$reason} | ConvertTo-Json -Compress }
try {
  Add-Type -AssemblyName UIAutomationClient
  Add-Type -AssemblyName UIAutomationTypes
  $request = [Console]::In.ReadToEnd() | ConvertFrom-Json
  $b = $request.binding
  $AE=[System.Windows.Automation.AutomationElement]
  $scope=[System.Windows.Automation.TreeScope]
  function Exact($root,$scopeValue,$condition) {
    $all=$root.FindAll($scopeValue,$condition)
    if ($all.Count -ne 1) { throw "not unique" }
    return $all.Item(0)
  }
  function Cond($property,$value) { return [System.Windows.Automation.PropertyCondition]::new($property,$value) }
  function Both($a,$c) { return [System.Windows.Automation.AndCondition]::new([System.Windows.Automation.Condition[]]@($a,$c)) }
  function Match($id,$name,$className) {
    $c=$null
    if ($id) { $c=Cond ($AE::AutomationIdProperty) ([string]$id) }
    if ($name) {
      $n=Cond ($AE::NameProperty) ([string]$name)
      if ($null -ne $c) { $c=Both $c $n } else { $c=$n }
    }
    if ($className) {
      $n=Cond ($AE::ClassNameProperty) ([string]$className)
      if ($null -ne $c) { $c=Both $c $n } else { $c=$n }
    }
    if ($null -eq $c) { throw "empty condition" }
    return $c
  }
  function Permitted { return ($request.guard -and (Test-Path -LiteralPath ([string]$request.guard) -PathType Leaf)) }
  $windowCondition=Cond ($AE::NameProperty) ([string]$b.title)
  $headerCondition=Match $b.header_id $b.header_name ''
  $editCondition=Match $b.composer_id $b.composer_name $b.composer_class
  $buttonCondition=Match $b.send_id $b.send_name ''
  function FindWindow {
    return (Exact ($AE::RootElement) ($scope::Children) $windowCondition)
  }
  function FindRoot {
    $w=FindWindow
    if ($w.Current.IsOffscreen) { throw "inactive window" }
    if ($b.root_name) {
      $docCondition=Both (Cond ($AE::NameProperty) ([string]$b.root_name)) (Cond ($AE::ControlTypeProperty) ([System.Windows.Automation.ControlType]::Document))
      $r=Exact $w ($scope::Descendants) $docCondition
      if ($r.Current.IsOffscreen) { throw "inactive root" }
      return $r
    }
    return $w
  }
  function Generating($root) {
    foreach ($name in @('停止生成','停止回答','停止回复','Stop generating','Stop streaming')) {
      $els=$root.FindAll(($scope::Descendants),(Cond ($AE::NameProperty) $name))
      foreach ($e in $els) { if (-not $e.Current.IsOffscreen) { return $true } }
    }
    return $false
  }
  function VisibleSend($r) {
    $raw=$r.FindAll(($scope::Descendants),$buttonCondition)
    $vis=@()
    foreach ($c in $raw) { if (-not $c.Current.IsOffscreen) { $vis += $c } }
    if ($vis.Count -gt 1) {
      $primary=@()
      foreach ($c in $vis) { if ($c.Current.ClassName -like 'GRgSLq_primary*') { $primary += $c } }
      if ($primary.Count -eq 1) { return ,$primary }
    }
    return ,$vis
  }
  $root=FindRoot
  $header=Exact $root ($scope::Descendants) $headerCondition
  $edit=Exact $root ($scope::Descendants) $editCondition
  if ($header.Current.IsOffscreen -or $edit.Current.IsOffscreen) { throw "wrong conversation" }
  if (Generating $root) { Result 'busy' 'Generating.'; exit 0 }
  if (-not $edit.Current.IsEnabled) { Result 'busy' 'Not ready.'; exit 0 }
  $value=$edit.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
  if ($value.Current.IsReadOnly) { Result 'busy' 'Not ready.'; exit 0 }
  if ($value.Current.Value.Length -ne 0) { throw "draft present" }
  $buttons=VisibleSend $root
  if ($buttons.Count -gt 1) { throw "ambiguous send" }
  if ($buttons.Count -eq 1 -and -not $buttons.Item(0).Current.IsOffscreen -and $buttons.Item(0).Current.IsEnabled) {
    $invoke=$buttons.Item(0).GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
  } else {
    if (-not $b.idle_name) { Result 'busy' 'No idle signal.'; exit 0 }
    $idleCondition=Match $b.idle_id $b.idle_name ''
    $idle=$root.FindAll(($scope::Descendants),$idleCondition)
    if ($idle.Count -gt 1) { throw "ambiguous idle control" }
    if ($idle.Count -eq 0 -or $idle.Item(0).Current.IsOffscreen -or -not $idle.Item(0).Current.IsEnabled) { Result 'busy' 'Not idle.'; exit 0 }
  }
  if ($request.mode -eq 'probe') { Result 'ready' 'Controls verified.'; exit 0 }
  if ($request.mode -ne 'send') { throw "invalid mode" }
  if (-not (Permitted)) { Result 'canceled' 'Stopped.'; exit 0 }
  # DSH SetValue is a no-op; paste once, then read back before sending.
  function Composer {
    $r=FindRoot
    $h=Exact $r ($scope::Descendants) $headerCondition
    $e=Exact $r ($scope::Descendants) $editCondition
    $v=$e.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
    return $r,$h,$e,$v
  }
  if (-not $request.text -or ([string]$request.text).Length -gt 12000) { throw "invalid instruction" }
  $code='FOCUS'
  Add-Type -AssemblyName System.Windows.Forms
  Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class RoomNative {
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern uint GetClipboardSequenceNumber();
    [DllImport("user32.dll")] public static extern short GetAsyncKeyState(int vKey);
}
'@
  function Canonical([string]$x) {
    return $x.Replace("`r`n","`n").Replace("`r","`n")
  }
  $wanted=Canonical ([string]$request.text)
  $w=FindWindow
  $hwnd=[IntPtr]$w.Current.NativeWindowHandle
  if ($hwnd -eq [IntPtr]::Zero -or -not [RoomNative]::IsWindow($hwnd)) { throw "invalid native window" }
  function SameForeground {
    return ([RoomNative]::IsWindow($hwnd) -and [RoomNative]::GetForegroundWindow() -eq $hwnd)
  }
  function ExactFocus($e) {
    if (-not (SameForeground)) { return $false }
    if ($e.Current.HasKeyboardFocus) { return $true }
    $f=$AE::FocusedElement
    $id=$e.GetRuntimeId() -join ':'
    for ($i=0; $null -ne $f -and $i -lt 8; $i++) {
      if (($f.GetRuntimeId() -join ':') -eq $id) { return $true }
      $f=[System.Windows.Automation.TreeWalker]::RawViewWalker.GetParent($f)
    }
    return $false
  }
  function ModifiersUp {
    foreach ($key in @(0x10,0x11,0x12,0x5B,0x5C)) {
      if (([int][RoomNative]::GetAsyncKeyState($key) -band 0x8000) -ne 0) { return $false }
    }
    return $true
  }
  if (-not (SameForeground)) {
    # Respect Windows foreground restrictions.
    [void][RoomNative]::SetForegroundWindow($hwnd)
  }
  for ($i=0;$i -lt 8 -and -not (SameForeground);$i++) { Start-Sleep -Milliseconds 100 }
  if (-not (SameForeground)) { Result 'failed' 'Foreground unavailable.' 'FOCUS'; exit 0 }
  $root,$header,$edit,$value=Composer
  if ($header.Current.IsOffscreen -or $edit.Current.IsOffscreen -or -not $edit.Current.IsEnabled -or $value.Current.IsReadOnly -or $value.Current.Value.Length -ne 0 -or (Generating $root)) { Result 'failed' 'Not idle.' 'NOT_IDLE'; exit 0 }
  $edit.SetFocus()
  for ($i=0;$i -lt 8 -and -not (ExactFocus $edit);$i++) { Start-Sleep -Milliseconds 100 }
  if (-not (ExactFocus $edit) -or -not (ModifiersUp)) { Result 'failed' 'Focus not safe.' 'FOCUS'; exit 0 }
  if (-not (Permitted)) { Result 'canceled' 'Stopped before paste.' 'STOP'; exit 0 }

  # Save the clipboard object without reading content; preserve newer copies.
  $code='CLIPBOARD'
  $clip=[System.Windows.Forms.Clipboard]
  $oldSeq=[RoomNative]::GetClipboardSequenceNumber()
  if ($oldSeq -eq 0) { throw "clipboard inaccessible" }
  $oldData=$clip::GetDataObject()
  if ([RoomNative]::GetClipboardSequenceNumber() -ne $oldSeq) { Result 'failed' 'Clipboard changed.' 'CLIPBOARD_CHANGED'; exit 0 }
  $clipOwned=$false
  $clipRestored=$true
  $pasteVerified=$false
  try {
    $data=New-Object System.Windows.Forms.DataObject
    $mark='RoomPaste.'+[Guid]::NewGuid().ToString('N')
    $data.SetData([System.Windows.Forms.DataFormats]::UnicodeText,[string]$request.text)
    $data.SetData($mark,$false,'1')
    $clip::SetDataObject($data,$true,3,30)
    $ownSeq=[RoomNative]::GetClipboardSequenceNumber()
    $clipOwned=$true
    $root,$header,$edit,$value=Composer
    $code='BEFORE_PASTE'
    if (-not (Permitted)) { throw "stopped" }
    if ($header.Current.IsOffscreen -or $edit.Current.IsOffscreen -or -not $edit.Current.IsEnabled -or $value.Current.IsReadOnly -or $value.Current.Value.Length -ne 0 -or (Generating $root) -or -not (ExactFocus $edit) -or -not (ModifiersUp)) { throw "focus or draft changed" }
    if ($ownSeq -eq 0 -or [RoomNative]::GetClipboardSequenceNumber() -ne $ownSeq -or -not ($clip::ContainsData($mark))) { $code='CLIPBOARD_CHANGED'; throw "clipboard changed" }
    if (-not (Permitted) -or -not (SameForeground)) { $code='BEFORE_PASTE'; throw 'state changed' }
    $stage='uncertain'
    $code='PASTE_VERIFY'
    [System.Windows.Forms.SendKeys]::SendWait('^v')
    for ($i=0;$i -lt 18;$i++) {
      if (-not (Permitted)) { $code='STOP_AFTER_PASTE'; break }
      if (-not (SameForeground)) { $code='FOCUS_AFTER_PASTE'; break }
      $root,$header,$edit,$value=Composer
      if ($header.Current.IsOffscreen -or $edit.Current.IsOffscreen -or (Generating $root)) { $code='FOCUS_AFTER_PASTE'; break }
      if ((Canonical $value.Current.Value) -ceq $wanted) { $pasteVerified=$true; break }
      Start-Sleep -Milliseconds 100
    }
  } finally {
    if ($clipOwned -and $ownSeq -eq 0) { $clipRestored=$false }
    if ($clipOwned -and $ownSeq -ne 0 -and [RoomNative]::GetClipboardSequenceNumber() -eq $ownSeq) {
      try {
        if ($clip::ContainsData($mark)) {
          if ($null -eq $oldData) { $clip::Clear() }
          else { $clip::SetDataObject($oldData,$true,3,30) }
        } else { $clipRestored=$false; $code='CLIPBOARD_RESTORE'; $stage='uncertain' }
      } catch { $clipRestored=$false; $code='CLIPBOARD_RESTORE'; $stage='uncertain' }
    }
    $oldData=$null
  }
  if (-not $clipRestored) { Result 'uncertain' 'Restore failed.' 'CLIPBOARD_RESTORE'; exit 0 }
  if (-not $pasteVerified) { Result 'uncertain' 'Paste unconfirmed.' $code; exit 0 }

  $buttonCondition=[System.Windows.Automation.OrCondition]::new([System.Windows.Automation.Condition[]]@($buttonCondition,(Cond ($AE::NameProperty) '插话发送')))
  $code='SEND_NOT_READY'
  for ($i=0;$i -lt 18;$i++) {
    if (-not (Permitted)) { Result 'uncertain' 'Stopped after paste.' 'STOP_AFTER_PASTE'; exit 0 }
    if (-not (SameForeground)) { Result 'uncertain' 'Focus changed after paste.' 'FOCUS_AFTER_PASTE'; exit 0 }
    $root=FindRoot
    $buttons=VisibleSend $root
    if ($buttons.Count -gt 1) { throw "ambiguous send" }
    if ($buttons.Count -eq 1 -and -not $buttons.Item(0).Current.IsOffscreen -and $buttons.Item(0).Current.IsEnabled) { break }
    Start-Sleep -Milliseconds 100
  }
  $root,$header,$edit,$value=Composer
  $buttons=VisibleSend $root
  if ($buttons.Count -ne 1) { throw "send not ready" }
  $button=$buttons.Item(0)
  $code='SEND_VERIFY'
  if ($header.Current.IsOffscreen -or $edit.Current.IsOffscreen -or $button.Current.IsOffscreen -or -not $button.Current.IsEnabled -or (Canonical $value.Current.Value) -cne $wanted -or (Generating $root) -or -not (ExactFocus $edit)) { throw "send not verified" }
  if (-not (Permitted)) { Result 'uncertain' 'Stopped after paste.' 'STOP_AFTER_PASTE'; exit 0 }
  $code='INVOKE'
  $button.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
  $code='SEND_UNCONFIRMED'
  for ($i=0;$i -lt 15;$i++) {
    if (-not (SameForeground)) { break }
    $root=FindRoot
    $header=Exact $root ($scope::Descendants) $headerCondition
    if ($header.Current.IsOffscreen) { break }
    if (Generating $root) { Result 'sent' 'Generation observed.' 'SENT'; exit 0 }
    $edit=Exact $root ($scope::Descendants) $editCondition
    $value=$edit.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
    if ($value.Current.Value.Length -eq 0) { Result 'sent' 'Composer cleared.' 'SENT'; exit 0 }
    Start-Sleep -Milliseconds 100
  }
  Result 'uncertain' 'Send unconfirmed.' 'SEND_UNCONFIRMED'
} catch {
  if ($stage -eq 'uncertain') { Result 'uncertain' 'No auto resend.' $code }
  else { Result 'failed' 'Controls unavailable.' $code }
}
