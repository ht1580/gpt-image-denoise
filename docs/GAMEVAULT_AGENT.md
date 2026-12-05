# GAMEVAULT_AGENT.md：由 Agent 完成游戏备份、移出与链接恢复的操作手册

> **用途**：这是一份写给 Claude Code 等 agent 的操作规程。不需要额外的程序：agent 在用户的 Windows 电脑上，用 PowerShell 按本文执行全部操作。
> **用法**：
> 1. 把本文件放到备份盘根目录（例如 `E:\GameVault\`），可以改名为 `CLAUDE.md`。
> 2. 用**管理员 PowerShell** 进入该目录，启动 `claude`。
> 3. 下达指令，例如“按 GAMEVAULT 备份 Steam 的 Elden Ring，打包文件，校验后从 Steam 移除”，或者“恢复本目录下所有游戏”。
>
> **适用**：Windows 10/11；Steam、EA app。**Steam 或 EA app 客户端本身被卸载后，同样可以恢复。**
> **重点**：完整记录并重建链接和配置。游戏本体用 zip 或 rar 打包即可，不追求压缩率。

---

## 0. Agent 铁律（任何情况都不能违反）

1. **先出计划再动手**。每个游戏先列出“将要记录 / 打包 / 删除 / 修改的内容”，用户确认后才执行。只读的扫描不需要确认。
2. **不校验不删除**。归档必须用 `7z t`（或 `rar t`）测试通过，并且文件数和总字节数与源目录一致，才允许删除或卸载原游戏。
3. **客户端运行时，不修改客户端的文件**。改动 `*.acf`、`libraryfolders.vdf`、`localconfig.vdf` 之前，先关闭 Steam 并确认进程已经消失。
4. **改动前先备份**。修改任何客户端文件或注册表之前，先复制成 `<原名>.gvbak`，或用 `reg export` 导出。
5. **边做边记录**。每完成一步就更新 `vault.json` 并追加到 `vault.log`。中断后，按 `vault.json` 里的 `status` 继续。
6. **不直接导入 `HKLM\SYSTEM\...\Services` 注册表**。反作弊和驱动服务一律通过运行厂商安装器重建。
7. **不自己编造路径**。存档和配置路径来自 Ludusavi 的路径库或 PCGamingWiki；查不到时询问用户。
8. **删除前列出清单**，逐条展示给用户，等用户回复“确认”后再执行。

---

## 1. 备份仓库结构

```
E:\GameVault\
├─ GAMEVAULT_AGENT.md          ← 本文件
├─ vault.log                   ← 全局操作日志
├─ _system\
│  ├─ installers\              ← SteamSetup.exe、EAappInstaller.exe（可选，离线恢复用）
│  ├─ tools\                   ← 7z / ludusavi.exe / nvidiaProfileInspector.exe（可选）
│  └─ nvidia\                  ← NVIDIA 驱动配置快照
└─ steam_1245620_ELDEN RING\   ← 每个游戏一个目录：<store>_<id>_<name>
   ├─ vault.json               ← 本游戏的全部链接与配置记录（核心）
   ├─ files.zip                ← 游戏本体（可选，可以分卷 files.zip.001…）
   ├─ workshop.zip             ← 创意工坊内容（可选）
   ├─ client\                  ← appmanifest_*.acf、appworkshop_*.acf、installerdata.xml
   ├─ reg\                     ← *.reg
   ├─ shortcuts\               ← .lnk / .url 原件
   ├─ userdata\<accountid>\    ← Steam userdata\<acct>\<appid> 副本
   ├─ saves\                   ← Ludusavi 备份输出
   └─ extra\                   ← 用户指定或 agent 查到的其他配置目录
```

### 1.1 `vault.json` 模板

字段缺失就写 `null`，不能省略键。

```json
{
  "schema": 1,
  "status": "planned | collected | archived | verified | removed | restored",
  "store": "steam | ea",
  "id": "1245620",
  "name": "ELDEN RING",
  "created": "2026-12-05T10:00:00+08:00",
  "install_dir": "D:\\SteamLibrary\\steamapps\\common\\ELDEN RING",
  "steam": {
    "root": "C:\\Program Files (x86)\\Steam",
    "library": "D:\\SteamLibrary",
    "installdir": "ELDEN RING",
    "buildid": "123456",
    "acf": "client\\appmanifest_1245620.acf",
    "workshop_acf": null,
    "workshop_dir": null,
    "launch_options": { "12345678": "-novid" },
    "userdata_accounts": ["12345678"]
  },
  "ea": {
    "installerdata": "client\\installerdata.xml",
    "content_ids": [],
    "uninstall_key": null,
    "uninstall_string": null
  },
  "archive": {
    "file": "files.zip",
    "tool": "7z",
    "files": 1234,
    "bytes": 50000000000,
    "excluded_links": [],
    "tested": true
  },
  "links": [
    {
      "type": "Junction | SymbolicLink | HardLink",
      "link": "C:\\Users\\u\\AppData\\Roaming\\EldenRing",
      "target": "D:\\Saves\\EldenRing",
      "scope": "internal | external-in | external-out"
    }
  ],
  "shortcuts": [
    { "file": "shortcuts\\ELDEN RING.url", "path": "C:\\Users\\u\\Desktop\\ELDEN RING.url", "target": "steam://rungameid/1245620" }
  ],
  "registry": [
    { "file": "reg\\uninstall.reg", "key": "HKLM\\SOFTWARE\\WOW6432Node\\...\\Steam App 1245620", "view": "64" }
  ],
  "reg_values": [
    {
      "key": "HKCU\\Software\\Microsoft\\DirectX\\UserGpuPreferences",
      "name": "D:\\...\\eldenring.exe",
      "type": "String",
      "data": "GpuPreference=2;"
    }
  ],
  "firewall": [
    { "DisplayName": "...", "Direction": "Inbound", "Action": "Allow", "Profile": "Any", "Enabled": "True", "Program": "...", "Protocol": "Any", "LocalPort": "Any" }
  ],
  "services": [
    { "Name": "...", "PathName": "...", "StartMode": "Manual", "kind": "service | driver" }
  ],
  "anticheat": [
    { "vendor": "EasyAntiCheat", "cmd": "<install_dir>\\EasyAntiCheat\\EasyAntiCheat_EOS_Setup.exe install <productid>" }
  ],
  "saves": { "method": "ludusavi | manual", "dir": "saves", "ok": true },
  "extra": [ { "src": "C:\\Users\\u\\Documents\\My Games\\X", "stored": "extra\\0" } ],
  "nvidia": { "nip": null, "drs_snapshot": "_system\\nvidia\\2026-12-05" },
  "notes": []
}
```

路径一律写**绝对路径**。恢复到新位置时，由 agent 统一做前缀替换（见 5.2）。

---

## 2. 通用变量与检查（每次会话先执行）

```powershell
# 是否管理员（恢复操作必须是管理员）
([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

# Steam 根目录（未安装时为空）
$SteamRoot = (Get-ItemProperty 'HKCU:\Software\Valve\Steam' -EA SilentlyContinue).SteamPath -replace '/','\'
if (-not $SteamRoot) { $SteamRoot = (Get-ItemProperty 'HKLM:\SOFTWARE\WOW6432Node\Valve\Steam' -EA SilentlyContinue).InstallPath }

# EA app 是否安装
Test-Path 'C:\Program Files\Electronic Arts\EA Desktop\EA Desktop\EADesktop.exe'

# 7-Zip（没有就安装：winget install -e --id 7zip.7zip）
$7z = @("$env:ProgramFiles\7-Zip\7z.exe", "E:\GameVault\_system\tools\7z.exe") | ? { Test-Path $_ } | Select -First 1

# 推荐使用 PowerShell 7（pwsh）：递归遍历时不会钻进链接目录
```

**关闭 Steam 并确认：**

```powershell
& "$SteamRoot\steam.exe" -shutdown
$t = 0
while ((Get-Process steam -EA SilentlyContinue) -and $t -lt 60) { Start-Sleep 2; $t += 2 }
if (Get-Process steam -EA SilentlyContinue) { throw "Steam 仍在运行，停止操作" }
```

关闭 EA app 时使用 `Get-Process EADesktop,EABackgroundService -EA SilentlyContinue`。先请用户手动退出；用户同意后才可以 `Stop-Process`。

---

## 3. 流程 A：扫描（只读）

### 3.1 Steam

1. 读取 `$SteamRoot\steamapps\libraryfolders.vdf`，取出每个 `"path"`，得到全部库目录。
2. 对每个库执行：

   ```powershell
   Get-ChildItem "$lib\steamapps\appmanifest_*.acf"
   ```

   读取每个 acf 的 `appid`、`name`、`installdir`、`StateFlags`、`buildid`、`SizeOnDisk`、`LastPlayed`。
3. 查找孤儿目录：`steamapps\common` 下没有对应 acf 的目录，是已卸载但文件还在的游戏。单独列出。
4. 扫盘找没有登记的库：

   ```powershell
   Get-PSDrive -PSProvider FileSystem | % {
     Get-ChildItem $_.Root -Directory -Depth 2 -Filter steamapps -EA SilentlyContinue
   }
   ```

5. 忽略 appid `228980`（Steamworks Common Redistributables）。

### 3.2 EA

```powershell
$u = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
     'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*'
Get-ItemProperty $u -EA SilentlyContinue |
  ? { $_.Publisher -match 'Electronic Arts' -or ($_.InstallLocation -and (Test-Path (Join-Path $_.InstallLocation '__Installer\installerdata.xml'))) } |
  Select DisplayName, InstallLocation, UninstallString, PSPath

# 扫盘：每个 EA 游戏目录下都有 __Installer\installerdata.xml
Get-PSDrive -PSProvider FileSystem | % {
  Get-ChildItem $_.Root -Directory -Depth 3 -Filter __Installer -EA SilentlyContinue |
    ? { Test-Path (Join-Path $_.FullName 'installerdata.xml') } |
    % { $_.Parent.FullName }
}
```

### 3.3 输出

给用户一张表：商店、ID、名称、路径、大小、最后游玩时间，以及是否有外部链接或反作弊（这两项在备份采集时补上）。

---

## 4. 流程 B：备份（采集链接与配置，可选打包本体）

下面以 `$G`（游戏安装目录）、`$V`（该游戏的 vault 目录）、`$AppId` 为例。每一节完成后立即写入 `vault.json`。

### 4.1 客户端状态

**Steam：**

- 复制 `<lib>\steamapps\appmanifest_<appid>.acf` 到 `$V\client\`。
- 如果存在，复制 `<lib>\steamapps\workshop\appworkshop_<appid>.acf`，并记录 `workshop\content\<appid>` 目录。
- **启动参数**：对 `$SteamRoot\userdata\*\config\localconfig.vdf` 中的每个账号，在 `UserLocalConfigStore → Software → Valve → Steam → apps → <appid>` 下找 `LaunchOptions`，记录到 `steam.launch_options`。键名大小写可能不同，要忽略大小写匹配。
- 复制 `$SteamRoot\userdata\<acct>\<appid>\` 整个目录到 `$V\userdata\<acct>\`（包含 `remote` 云存档的本地副本）。

**EA：**

- 复制 `$G\__Installer\installerdata.xml` 到 `$V\client\`。
- 读出 `<contentID>` 列表，以及 XML 里所有形如 `[HKEY_...\...\值名]` 的注册表引用，作为 4.4 中要导出的键。
- 记录 Uninstall 项的 `PSPath` 和 `UninstallString`。

### 4.2 文件系统链接（重点）

**内部链接**：游戏目录里的链接，以及从游戏目录指向外部的链接。

```powershell
Get-ChildItem -LiteralPath $G -Recurse -Force -Attributes ReparsePoint -EA SilentlyContinue |
  Select FullName, LinkType, @{n='Target';e={"$($_.Target)"}}
```

- 目标在 `$G` 内的，记为 `scope=internal`。
- 目标在 `$G` 外的，记为 `scope=external-out`。如果目标是存档或 mod，也一并复制到 `$V\extra\` 并记录。

**外部指向游戏的链接**（`external-in`）：

```powershell
$roots = [Environment]::GetFolderPath('MyDocuments'), "$env:USERPROFILE\Saved Games",
         $env:APPDATA, $env:LOCALAPPDATA, "$env:USERPROFILE\AppData\LocalLow",
         (Split-Path $G -Parent)
Get-ChildItem $roots -Recurse -Depth 4 -Force -Attributes ReparsePoint -EA SilentlyContinue |
  ? { "$($_.Target)".StartsWith($G, 'OrdinalIgnoreCase') } |
  Select FullName, LinkType, @{n='Target';e={"$($_.Target)"}}
```

**硬链接**（少见）：可以用 `fsutil hardlink list <文件>` 抽查游戏主 exe 和 dll。发现后记录，`type` 写 `HardLink`。

### 4.3 快捷方式

```powershell
$sh = New-Object -ComObject WScript.Shell
$dirs = 'Desktop','CommonDesktopDirectory','Programs','CommonPrograms' | % { [Environment]::GetFolderPath($_) }
Get-ChildItem $dirs -Recurse -Include *.lnk,*.url -EA SilentlyContinue | % {
  if ($_.Extension -eq '.lnk') {
    $s = $sh.CreateShortcut($_.FullName)
    $tg = $s.TargetPath
    $ar = $s.Arguments
  } else {
    $tg = (Select-String -LiteralPath $_.FullName -Pattern '^URL=(.*)$').Matches[0].Groups[1].Value
    $ar = ''
  }
  [pscustomobject]@{ Path = $_.FullName; Target = $tg; Args = $ar }
} | ? { $_.Target -match "rungameid/$AppId\b" -or ("$($_.Target)").StartsWith($G, 'OrdinalIgnoreCase') }
```

把匹配到的文件原样复制到 `$V\shortcuts\`，并记录原路径。

### 4.4 注册表

导出用 `reg export "<键>" "$V\reg\<n>.reg" /y`。如果是 32 位视图的键，加 `/reg:32`，并记 `view=32`。

| 来源 | 键 |
|---|---|
| Steam 卸载项 | `HKLM\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Steam App <appid>` |
| EA 安装键 | 4.1 中从 installerdata.xml 解析出的键（通常在 `HKLM\SOFTWARE\WOW6432Node\EA Games\...` 或 `...\Electronic Arts\...`）以及 Uninstall 项 |
| App Paths | 遍历 `HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\*`，默认值或 `Path` 位于 `$G` 下的键 |
| 游戏自身设置或存档 | Ludusavi 路径库中该游戏的 `registry` 条目（见 4.6） |

**按值记录**：这些键是多程序共享的，不能整键导出，否则恢复时会覆盖别的程序。只记录值名或值以 `$G` 开头的项，写进 `reg_values`。

```powershell
# GPU 偏好
(Get-ItemProperty 'HKCU:\Software\Microsoft\DirectX\UserGpuPreferences' -EA SilentlyContinue).PSObject.Properties |
  ? { $_.Name.StartsWith($G, 'OrdinalIgnoreCase') }

# 兼容性设置（HKCU 和 HKLM 各查一次）
'HKCU:\Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers',
'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers' | % {
  (Get-ItemProperty $_ -EA SilentlyContinue).PSObject.Properties | ? { $_.Name.StartsWith($G, 'OrdinalIgnoreCase') }
}
```

### 4.5 防火墙、服务、反作弊

```powershell
# 防火墙：只记录，恢复时重建
Get-NetFirewallApplicationFilter -EA SilentlyContinue |
  ? { [Environment]::ExpandEnvironmentVariables($_.Program).StartsWith($G, 'OrdinalIgnoreCase') } | % {
    $r = $_ | Get-NetFirewallRule
    $p = $r | Get-NetFirewallPortFilter
    [pscustomobject]@{
      DisplayName = $r.DisplayName; Direction = "$($r.Direction)"; Action = "$($r.Action)"
      Profile = "$($r.Profile)"; Enabled = "$($r.Enabled)"; Program = $_.Program
      Protocol = "$($p.Protocol)"; LocalPort = "$($p.LocalPort)"
    }
  } | ConvertTo-Json

# 程序路径在游戏目录里的服务和内核驱动：只记录，不导出注册表
Get-CimInstance Win32_Service,Win32_SystemDriver |
  ? { $_.PathName -and $_.PathName.Replace('"','').StartsWith($G, 'OrdinalIgnoreCase') } |
  Select Name, PathName, StartMode, @{n='kind';e={$_.CimClass.CimClassName}}
```

**反作弊**：这类服务通常装在 Program Files 里，所以要在游戏目录里找它的安装器。

| 厂商 | 查找方式 | 恢复时执行 |
|---|---|---|
| EasyAntiCheat | 查找 `$G\**\EasyAntiCheat\Settings.json`，取 `productid` | `EasyAntiCheat_EOS_Setup.exe install <productid>`（老版本为 `EasyAntiCheat_Setup.exe`） |
| BattlEye | 查找 `$G\**\BattlEye\` | 通常由游戏启动器自动安装；如果有 `Install_BattlEye.bat` 就记录下来 |
| EA AntiCheat / 其他 | 在 `$G` 中搜索 `*AntiCheat*Install*.exe`、`*Setup*.exe` | 记录路径，恢复时请用户确认参数（**待真机验证**） |

### 4.6 存档与配置

**首选：Ludusavi**。如果没有，就下载最新版的 `ludusavi-*-win64.zip`，放到 `_system\tools\`。

```powershell
ludusavi manifest update
ludusavi backup --force --path "$V\saves" --by-steam-id $AppId   # Steam 游戏
ludusavi backup --force --path "$V\saves" "<游戏名>"               # EA 游戏，名称必须与路径库一致
```

**Ludusavi 找不到这个游戏时：**

1. 在 `https://raw.githubusercontent.com/mtkennerly/ludusavi-manifest/master/data/manifest.yaml` 中搜索游戏名，取 `files` 和 `registry` 条目。
2. 如果路径库也没有，查 PCGamingWiki 该游戏的 “Game data → Configuration file(s) location / Save game data location”。
3. 把查到的目录复制到 `$V\extra\<n>\`，写入 `extra`。

**用户自己的模组或配置**：询问用户有没有手动放在别处的 mod、ReShade 配置或启动器设置，一并加入 `extra`。

### 4.7 显卡驱动相关

- **NVIDIA 每游戏配置**：
  - 推荐用 NVIDIA Profile Inspector 打开该游戏的 profile，导出 `.nip` 到 `$V\`，记录 `nvidia.nip`。这一步可以请用户在图形界面里操作。
  - 每次备份运行时，额外做一次全局快照：

    ```powershell
    Copy-Item 'C:\ProgramData\NVIDIA Corporation\Drs\*.bin' "E:\GameVault\_system\nvidia\$(Get-Date -f yyyy-MM-dd)\" -Force
    ```

- **着色器缓存**（`%LOCALAPPDATA%\NVIDIA\DXCache`、`D3DSCache`、`steamapps\shadercache`）：会自动重建，**不备份**。
- **AMD**：在 Adrenalin 里把游戏配置截图或记录下来（无可靠的导出方式，**待真机验证**）。

### 4.8 打包游戏本体（可选，用户要求“移出 / 卸载”时必须做）

1. 把 4.2 中 `internal` 和 `external-out` 的链接加入排除列表。链接靠 `vault.json` 重建，不打进包里，避免把外部内容重复打包。
2. 打包：

   ```powershell
   & $7z a -tzip -mx=1 -mmt=on "$V\files.zip" "$G\*" -xr!"<链接名1>" -xr!"<链接名2>"
   ```

   - 目标盘是 FAT32/exFAT，或者要求分卷时，加 `-v4g`。
   - 用 rar 也可以：`rar a -m1 -ep1 -r "$V\files.rar" "$G\*"`，排除项用 `-x`。
3. 校验：

   ```powershell
   & $7z t "$V\files.zip"     # 必须输出 Everything is Ok
   ```

   再比对文件数和字节数：

   ```powershell
   $src = Get-ChildItem -LiteralPath $G -Recurse -File -Force -Attributes !ReparsePoint |
            Measure-Object Length -Sum
   ```

   与 `7z l "$V\files.zip"` 末行的文件数和大小对比。两项都一致，才把 `archive.tested` 设为 `true`、`status` 设为 `verified`。
4. Steam 创意工坊目录同样打包成 `workshop.zip`。

### 4.9 生成一键恢复入口

在 `$V` 写入 `恢复此游戏.txt`，内容是给 agent 的恢复指令：

> 按 E:\GameVault\GAMEVAULT_AGENT.md 流程 D 恢复本目录的游戏到原位置。

在仓库根目录维护 `恢复全部.txt`，列出所有游戏目录。

---

## 5. 流程 C：移出 / 卸载（可选，必须是 `status=verified`）

| 方式 | 适用 | 操作 |
|---|---|---|
| **C1 移出**（Steam） | 只想腾出空间，保留可逆 | ① 关闭 Steam（第 2 节）；② 删除 4.2 中记录的内部链接本身（用 `cmd /c rmdir "<junction>"` 或 `Remove-Item <link>`，**不要递归删除链接的目标**）；③ 把 acf 和 workshop acf **移到** `$V\client\`（不是复制）；④ 用户确认后执行 `Remove-Item -LiteralPath $G -Recurse -Force`；⑤ 启动 Steam，此时游戏显示为未安装。 |
| **C2 官方卸载**（Steam） | 想要最干净的状态 | `Start-Process "steam://uninstall/$AppId"`，由用户在 Steam 里确认 |
| **C3 官方卸载**（EA） | EA 游戏只用这种方式 | 用户在 EA app 里卸载；或者经用户确认后运行记录的 `UninstallString` |

完成后把 `status` 设为 `removed`。

---

## 6. 流程 D：恢复（含客户端已被卸载的情况）

### 6.1 准备

1. 确认当前是管理员 PowerShell（第 2 节）。
2. 读取 `vault.json`，算出目标路径：
   - 默认恢复到**原路径**。
   - 用户指定新位置时：
     - Steam 指定的是新库根目录，`install_dir = <新库>\steamapps\common\<installdir>`。
     - EA 直接指定新的游戏目录。
   - 生成路径映射 `{旧 install_dir → 新 install_dir}`。如果库变了，再加一条 `{旧 library → 新 library}`。后续**所有**路径（链接、快捷方式、reg 文件、reg_values、防火墙、服务）都做大小写不敏感的前缀替换。
3. 检查空间：目标盘可用空间要大于 `archive.bytes × 1.05`。

### 6.2 客户端不存在时先安装

| 客户端 | 安装方式 |
|---|---|
| Steam | `winget install -e --id Valve.Steam --accept-package-agreements --accept-source-agreements`；失败就运行 `_system\installers\SteamSetup.exe /S`，或从 `https://cdn.cloudflare.steamstatic.com/client/installer/SteamSetup.exe` 下载 |
| EA app | `winget install -e --id ElectronicArts.EADesktop ...`；失败就运行 `_system\installers\EAappInstaller.exe`，或从 `https://origin-a.akamaihd.net/EA-Desktop-Client-Download/installer-releases/EAappInstaller.exe` 下载 |

安装完成后，**让客户端以普通权限启动**：`explorer.exe steam://open/games`，避免从管理员终端直接启动导致客户端以管理员身份运行。然后请用户**登录**，登录完成后回复“继续”。再重新获取 `$SteamRoot`。

### 6.3 恢复游戏本体

```powershell
& $7z x "$V\files.zip" -o"$NewG" -aos     # -aos：跳过已存在的文件；用户要求覆盖时改用 -aoa
& $7z t "$V\files.zip"
```

解压完成后，抽查文件数是否与 `archive.files` 一致。

如果仓库里**没有** `files.zip`（只备份了链接和配置）：先完成 6.4 到 6.6 中不依赖游戏文件的步骤，再按 6.7 让客户端下载。下载完成后，**再执行一遍 6.5 到 6.6**，所有步骤都可以重复执行。

### 6.4 重建客户端识别

**Steam**（必须先关闭 Steam，第 2 节）：

1. **登记库**：如果新库不是 `$SteamRoot`，并且不在 `libraryfolders.vdf` 里：
   - 首选：请用户在 Steam → 设置 → 存储空间 → 添加驱动器 中选择该库目录，完成后再关闭 Steam。
   - 备选（agent 直接改）：先备份 `libraryfolders.vdf`，再在 `"libraryfolders"` 下加一个新编号的块：

     ```
     "N" { "path" "D:\\SteamLibrary" "label" "" "contentid" "<随机19位数字>" "totalsize" "0" "apps" { } }
     ```

     如果库目录下没有 `libraryfolder.vdf`，就创建一个：

     ```
     "libraryfolder" { "contentid" "<同一个数>" "label" "" }
     ```

2. **放回 acf**：确认游戏文件已存在后，把 `client\appmanifest_<appid>.acf` 复制到 `<库>\steamapps\`；workshop acf 放到 `<库>\steamapps\workshop\`，`workshop.zip` 解压到 `workshop\content\<appid>`。**没有游戏文件时不要放 acf。**
3. **启动参数**：对 `launch_options` 中的每个账号：
   - 如果本机存在 `userdata\<acct>\config\localconfig.vdf`：先备份，再在 `apps → <appid>` 下写入 `"LaunchOptions" "<值>"`（值里的 `"` 和 `\` 要转义）。
   - 如果原账号不在本机：询问用户写给哪个账号。
4. **userdata**：本机 `userdata\<acct>\<appid>` 不存在时整体复制回去。已经存在时**不要覆盖**，以 Steam 云为准，只在用户要求时覆盖。

**EA**：

1. 导入 `reg\` 下的 EA 安装键和 Uninstall 项（见 6.5 第 1 条，路径需要映射）。
2. 启动 EA app，查看游戏是否显示为已安装。
3. 如果没有识别：请用户在 EA app 中点击该游戏的“下载 / 安装”，**选择游戏目录的上一级**作为安装位置。EA app 发现文件已存在时会改为校验，只补缺失部分。
4. 校验完成后，通过 EA app 启动一次游戏，让它补装运行库和反作弊。

### 6.5 重建链接与系统设置（可重复执行）

1. **注册表文件**：
   - 读取 `reg\*.reg`（UTF-16），按路径映射替换。`.reg` 里的路径是双反斜杠形式 `C:\\Games\\X`，两种写法都要替换。
   - 另存为临时文件，执行 `reg import <tmp>.reg`；32 位视图的加 `/reg:32`。
2. **按值设置**：

   ```powershell
   New-ItemProperty -Path '<键 PS 路径>' -Name '<映射后的值名>' -Value '<值>' -PropertyType String -Force
   ```

   不存在的键先 `New-Item -Force` 创建。
3. **链接**：每条链接先检查 `link` 路径：
   - 不存在：创建。
     - Junction：`cmd /c mklink /J "<link>" "<target>"`
     - 目录符号链接：`cmd /c mklink /D "<link>" "<target>"`
     - 文件符号链接：`cmd /c mklink "<link>" "<target>"`
     - 硬链接：`cmd /c mklink /H "<link>" "<target>"`
     - `target` 不存在时：先从 `extra\` 恢复；仍然没有就报告。
   - 已存在且是同一个链接：跳过。
   - 已存在但是真实目录：**停下来询问用户**（可能是游戏首次运行时生成的新存档），不能删除或覆盖。
4. **快捷方式**：
   - 原路径不存在时，从 `shortcuts\` 复制回去。
   - 路径有映射时，`.lnk` 用 `WScript.Shell` 的 `CreateShortcut` 打开，修改 `TargetPath` 和 `WorkingDirectory` 后 `Save()`；`.url` 是文本文件，直接替换。
5. **防火墙**：先用 `Get-NetFirewallRule -DisplayName` 检查同名规则；不存在时：

   ```powershell
   New-NetFirewallRule -DisplayName <..> -Direction <..> -Action <..> -Program <映射后> -Profile <..> -Enabled <..>
   ```

   `Protocol` 和 `LocalPort` 不是 `Any` 时也要带上。
6. **服务和驱动**：已存在就跳过。不存在时**优先运行反作弊安装器**（下一条）；仍然缺失的，向用户展示 `sc.exe create` 命令，用户确认后执行：

   ```
   sc.exe create <Name> binPath= "<映射后PathName>" type= own|kernel start= demand
   ```

7. **反作弊**：按 `anticheat[].cmd` 执行（路径需要映射）。
8. **存档与配置**：

   ```powershell
   ludusavi restore --force --path "$V\saves" --by-steam-id $AppId   # EA 用游戏名
   ```

   把 `extra[]` 复制回 `src`（路径需要映射）。目标已存在时，先把现有内容改名为 `.gvbak-<时间>` 再复制。
9. **NVIDIA**：
   - 有 `.nip` 时，请用户用 Profile Inspector 导入。
   - 只有在用户刚重装显卡驱动、明确要求时，才恢复全局 DRS 快照：

     ```powershell
     Stop-Service NVDisplay.ContainerLocalSystem
     Copy-Item <快照>\*.bin 'C:\ProgramData\NVIDIA Corporation\Drs\' -Force
     Start-Service NVDisplay.ContainerLocalSystem
     ```

     这会覆盖所有游戏的配置，执行前必须告知用户。

### 6.6 收尾

**Steam**：用 `explorer.exe steam://open/games` 启动 Steam。

- 游戏应显示为“开始游戏”或“需要更新”（版本落后时只下载差量）。
- 显示异常时：右键 → 属性 → 已安装文件 → 验证完整性。

### 6.7 没有本体文件时，让客户端下载

- **Steam**：`explorer.exe "steam://install/$AppId"`，在弹出的对话框中选择 6.4 中登记的库。下载完成后执行 6.4 第 2 至 4 步，以及 6.5 第 3、4、6、7、8 步。
- **EA**：在 EA app 中安装到原父目录。完成后执行 6.5。

全部完成后，把 `status` 设为 `restored`，写日志，并告诉用户哪些项需要手动确认。

---

## 7. 验收清单（agent 在每个游戏结束时逐项报告 ✅ / ⚠️ / ❌）

**备份时：**

- [ ] `vault.json` 完整，所有键都在
- [ ] acf / installerdata 已保存
- [ ] 链接已列出（内部、外部指向游戏、游戏指向外部各几条）
- [ ] 快捷方式、注册表、按值记录的设置、防火墙、服务、反作弊已记录
- [ ] 存档和配置已备份（Ludusavi 成功，或 extra 已补全）
- [ ] 打包时：`7z t` 通过，文件数和字节数一致

**恢复后：**

- [ ] 客户端显示为已安装 / 可更新
- [ ] 启动参数在 Steam 属性中可以看到
- [ ] 所有链接存在，并指向正确目标（`Get-Item <link> | Select LinkType, Target`）
- [ ] 快捷方式能打开游戏
- [ ] 防火墙规则和反作弊服务存在
- [ ] 进入游戏后存档和画面设置都在
- [ ] 遗留问题清单

---

## 8. 常用指令模板（直接对 agent 说）

- “按 GAMEVAULT_AGENT.md 扫描本机所有 Steam 和 EA 游戏，按大小排序，标注 90 天未玩的。”
- “按 GAMEVAULT_AGENT.md 备份 Steam 的 `<游戏>` 到 `E:\GameVault`，只备份链接和配置，不打包本体。”
- “按 GAMEVAULT_AGENT.md 备份并打包 `<游戏>`，校验通过后用 C1 从 Steam 移出。”
- “按 GAMEVAULT_AGENT.md 恢复 `E:\GameVault` 下所有游戏到原位置；Steam 和 EA 没装的话先装好。”
- “按 GAMEVAULT_AGENT.md 把 `<游戏>` 恢复到 `F:\SteamLibrary`，所有路径做映射。”

---

## 9. 已知限制与待真机验证项

- EA app 没有官方的“定位已安装游戏”功能。用 6.4 中“安装到同一目录 → 校验”的方式恢复，可能需要用户点击一次。
- EA 的已安装列表 `C:\ProgramData\EA Desktop\...\IS` 是加密文件，密钥与硬件绑定，**禁止修改**。
- 换电脑或换硬件后，Denuvo、EA 等 DRM 可能需要重新激活（消耗激活次数），这与本流程无关。
- 待真机验证：
  - EA AntiCheat 安装器的参数
  - `localconfig.vdf` 被 Steam 云同步覆盖的时机（建议写入后立即启动 Steam 确认）
  - 新登记的库是否被 Steam 接受（失败时改用“设置 → 存储空间”手动添加）
  - AMD 按游戏配置的保存位置
- PowerShell 5.1 的 `Get-ChildItem -Recurse` 可能会进入链接目录，**优先使用 pwsh 7**。
