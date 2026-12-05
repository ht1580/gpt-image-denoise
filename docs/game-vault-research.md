# GameVault 研究报告：Steam / EA 游戏的压缩归档、隐藏与无损恢复

> 目标：把 Steam / EA app 的游戏**压缩归档（或备份后卸载）**，客户端里显示为“未安装”；同时记录原路径、链接、注册表、配置、驱动侧设置。解压后能**回到原位置、重建链接**，客户端重新识别为已安装。
> 范围：Windows 10/11（EA app 只有 Windows 版），Linux/Proton 作为附录。
> 标注说明：**【已核实】** = 有官方文档或多方来源；**【待本机验证】** = 推断或来源不足，实现前需在真机上确认。

---

## 0. 结论摘要

| 问题 | 结论 |
|---|---|
| 可行性 | **Steam：成功率高**。Steam 判断“已安装”只看 `steamapps/appmanifest_<appid>.acf`，游戏文件和 acf 一起放回，Steam 就会识别为已安装【已核实】。**EA：成功率中等**。EA app 的安装状态存在一个加密文件里，官方没有“定位已安装游戏”的按钮。最稳的做法是：恢复到**原路径**，导回注册表，再在 EA app 里点“安装”并选同一目录。这样 EA app 只做校验，几乎不重新下载。 |
| 压缩损失 | 所有推荐方案都是**无损**压缩，损失率为 0。真正的风险是归档文件损坏或漏备份。对策：逐文件哈希清单，加归档自校验（WIM integrity），可选再加 PAR2 冗余，并且**校验通过之前绝不删除原文件**。 |
| 压缩率预期 | 游戏资源大多已经压过（pak / bundle / 视频），常见压缩后体积为原来的 **0.6–0.95**。少数老游戏或未压缩游戏能到 0.3–0.5。参考 CompactGUI 的实测：BG3 用 LZX 约 0.88，Cities: Skylines 约 0.47，CS2 约 0.71–0.75。 |
| 推荐容器 | **WIM（wimlib）**。它能完整保存 NTFS 元数据：符号链接、Junction、硬链接、ADS、ACL；支持全档去重，以及 LZX / LZMS(solid) 压缩；自带完整性校验【已核实】。 |
| 配置/存档 | 直接复用 **Ludusavi** 和它的 manifest（数据来自 PCGamingWiki），覆盖存档、配置、注册表，不要自己维护路径库。 |
| 驱动相关 | NVIDIA 每游戏配置（DRS）用 **NVIDIA Profile Inspector** 导出 `.nip`；着色器缓存可以再生成，默认不备份；反作弊驱动和运行库要**重新运行其安装器**，不要直接拷贝注册表。 |
| Agent 的角色 | 核心操作写成**确定性的 CLI**（带 `--dry-run` 和 JSON 输出）。Claude Code 负责扫描后的决策、查询 PCGamingWiki 补全未知游戏的配置路径、排查恢复失败。不要让 agent 临场拼接删除命令。 |

---

## 1. 客户端机制（决定“显示为已卸载 / 已安装”的东西）

### 1.1 Steam

**数据位置**（`<Lib>` 是任一库目录）：

| 路径 | 作用 | 是否归档 |
|---|---|---|
| `<Lib>/steamapps/appmanifest_<appid>.acf` | **安装状态的唯一依据**。字段包括 `appid`、`name`、`installdir`、`StateFlags`（4 表示完全安装）、`buildid`、`InstalledDepots`、`UserConfig`（分支 / 语言）、`SizeOnDisk`、`LastPlayed` | 必须（移入归档，不要删除） |
| `<Lib>/steamapps/common/<installdir>/` | 游戏本体 | 必须 |
| `<Lib>/steamapps/workshop/appworkshop_<appid>.acf` 和 `workshop/content/<appid>/` | 创意工坊 | 有则归档 |
| `<Lib>/steamapps/shadercache/<appid>/` | Steam 着色器预缓存（可再生） | 可选 |
| `<Lib>/steamapps/compatdata/<appid>/` | Proton 前缀（Linux，**里面有存档**） | Linux 必须 |
| `<Lib>/steamapps/downloading/<appid>`、`temp/` | 未完成的下载 | 归档前要求下载已完成 |
| `<Steam>/steamapps/libraryfolders.vdf` | 库列表，以及 `apps{appid: size}` 缓存 | 只读取，必要时在 Steam 关闭时修正 |
| `<Steam>/userdata/<accountid>/<appid>/` | 云存档 `remote/` 和本地配置 | 归档一份（防云冲突） |
| `<Steam>/userdata/<accountid>/config/localconfig.vdf` | **启动参数** `LaunchOptions`、游玩时间等 | 抽取该 appid 段落记录下来 |

**隐藏（显示为未安装）的两种方式：**

- **A. 移走 acf（推荐用于“压缩但保留可逆”）**：先确认 Steam 已退出，再把 acf、游戏目录和 workshop 一起归档，然后从原位置删除。Steam 下次启动就会把它显示为未安装。【已核实】社区和多份指南都说明 Steam 只看 acf；不带 acf 的恢复会导致游戏变灰。
- **B. 官方卸载（对应“备份后卸载”）**：备份并校验完成后，调用 `steam://uninstall/<appid>`。这样会执行卸载脚本、清理 installscript 写入的注册表，状态最干净。

**恢复：**

1. Steam 退出。
2. 把文件解压到原库的 `common/<installdir>`，再放回 acf 和 workshop acf。
3. 如果原库已不存在，可以改放到任意已登记的库，acf 本身不需要改，因为 `installdir` 是相对路径。
4. 启动 Steam。如果 `buildid` 落后于当前版本，Steam 只下载差量更新；如果发现缺失或损坏，可以手动“验证完整性”，Steam 只补差异。

**运行库 / 首次运行：** installscript.vdf 用注册表 `HasRunKey`（DWORD）判断 Run Process 是否已执行，HKLM 写入位于 Wow6432Node【已核实，Steamworks 文档】。如果方式 B 卸载时清除了这些键，Steam 在首次启动时会自动重跑，这正是我们想要的。强制重跑的具体注册表键名【待本机验证】。

**Steam 自带备份**：属性 → 已安装文件 → “备份游戏文件”。这个功能仍然存在，但官方说明使用第三方安装器的游戏可能不适用，而且不能控制压缩格式，也不记录配置和链接【已核实】。只把它当作对照方案。

### 1.2 EA app（原 Origin）

| 位置 | 作用 |
|---|---|
| 游戏目录下的 `__Installer\installerdata.xml` | **每个 EA 游戏都有**【已核实，GameFinder wiki】。里面有 contentID，以及 installCheck 引用的注册表键（如 `HKLM\SOFTWARE\WOW6432Node\<Publisher>\<Game>\Install Dir`） |
| `__Installer\Touchup.exe`、`cleanup.exe` 等 | EA 的安装后步骤：注册表、运行库、反作弊 |
| `HKLM\SOFTWARE\WOW6432Node\EA Games\…`、`…\Electronic Arts\…`、`…\Microsoft\Windows\CurrentVersion\Uninstall\…` | 安装目录键和卸载项 |
| `C:\ProgramData\EA Desktop\…\IS` | EA app 的已安装列表：AES-256-CBC 加密的 JSON（`installInfos`）。**密钥由硬件信息派生**，换 CPU、GPU、主板或 C 盘后无法解密【已核实】 |
| `C:\ProgramData\Electronic Arts\EA Services\License\` | 离线授权文件（建议一并备份，避免重新激活）【待本机验证：各游戏情况不同】 |

**隐藏：** 推荐**备份后走官方卸载**。如果只是移走文件，EA app 会显示“修复 / 找不到文件”之类的异常状态，不能算干净的“未安装”。

**恢复（成功率最高的路径）：**

1. 解压到**原路径**（一定要记录原路径）。
2. 导入记录的注册表键。
3. 启动 EA app；如果它没有自动识别，就对该游戏点“安装”，并选择同一个父目录。EA app 发现文件已存在，会改为校验，只补缺失部分。这是 EA 论坛公认的做法【已核实，社区方案】。
4. 运行 `__Installer` 中的 Touchup 安装步骤，或者直接从 EA app 启动一次，让它补上反作弊和运行库。

**不建议**直接修改 IS 文件。它与硬件绑定、格式未公开，EA app 更新后也随时可能变化。只读用途（扫描已安装列表）可以借助 GameFinder 的 EADesktop handler，失败时回退到注册表加扫盘。

---

## 2. 需要记录 / 归档的完整清单（“链接”的定义）

每个游戏生成一份 `vault.json`。下面按类别列出：

1. **主体文件**：安装目录、workshop、DLC 子目录。
2. **客户端状态**：Steam acf、appworkshop acf、`localconfig.vdf` 中该 app 的段落（启动参数）；EA 的 installerdata.xml 和注册表键。
3. **文件系统链接**：
   - 游戏目录**内部**的符号链接、Junction、硬链接。WIM 会原样保存。
   - **外部指向游戏目录**的链接，以及**游戏目录指向外部**的链接（例如用户用 `mklink /J` 把存档或 mod 挪到别处）。扫描 Documents、AppData、Saved Games 和各库根目录中的重解析点，记录 `{link, target, type}`。
   - `.lnk` / `.url` 快捷方式：桌面、开始菜单，目标在游戏目录或使用 `steam://rungameid/<appid>`。
4. **注册表**：卸载项、`App Paths`、EA 安装键、Ludusavi manifest 中列出的游戏键（存档或设置）。用 `reg export` 导出 `.reg`，恢复时如果路径变了，需要先改写路径。
5. **存档与配置**：交给 Ludusavi（`ludusavi backup --api ... "<游戏名>"`），它的 manifest 已经区分 `save` 和 `config` 标签，并按商店和系统过滤【已核实】。
6. **Windows 侧按 exe 路径绑定的设置**（路径不变时恢复后会自动生效，但卸载可能清掉，因此要记录）：
   - GPU 偏好：`HKCU\Software\Microsoft\DirectX\UserGpuPreferences`（值名为 exe 全路径）
   - 兼容性标志：`HKCU\Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers`
   - 防火墙规则：`Get-NetFirewallApplicationFilter` 中 Program 位于游戏目录的规则
   - Defender 排除项（如有）
7. **驱动 / GPU**：见第 4 节。
8. **系统服务 / 内核驱动**（反作弊）：`HKLM\SYSTEM\CurrentControlSet\Services` 中 ImagePath 指向游戏目录的项，或者已知名称（EasyAntiCheat、BEService、EAAntiCheat 等）。**只记录，不直接导出注册表**；恢复时运行厂商安装器，例如 `EasyAntiCheat_EOS_Setup.exe install <productid>`。

`vault.json` 示例：

```json
{
  "schema": 1,
  "store": "steam",
  "id": "620",
  "name": "Portal 2",
  "original": {
    "library": "D:/SteamLibrary",
    "install_dir": "D:/SteamLibrary/steamapps/common/Portal 2",
    "buildid": "1234567",
    "size_bytes": 12884901888
  },
  "client_state": {
    "acf": "client/appmanifest_620.acf",
    "workshop_acf": "client/appworkshop_620.acf",
    "launch_options": "-novid",
    "hidden_mode": "acf_moved"
  },
  "archive": {
    "format": "wim",
    "compression": "LZMS-solid",
    "file": "Portal 2.wim",
    "par2": true,
    "files": 8123,
    "hash_list": "hashes.xxh3"
  },
  "links": [
    {"type": "junction", "link": "C:/Users/u/Documents/My Games/X", "target": "D:/SteamLibrary/.../saves"}
  ],
  "shortcuts": [
    {"path": "C:/Users/u/Desktop/Portal 2.url", "target": "steam://rungameid/620"}
  ],
  "registry": ["reg/uninstall.reg", "reg/game.reg"],
  "ludusavi": "saves/",
  "gpu": {
    "nvidia_profile": "gpu/Portal 2.nip",
    "gpu_preference": "GpuPreference=2;"
  },
  "services": [
    {"name": "EasyAntiCheat_EOS", "reinstall": "EasyAntiCheat/EasyAntiCheat_EOS_Setup.exe install <id>"}
  ],
  "verified_at": "2026-12-05T10:00:00Z"
}
```

---

## 3. 压缩与“零损失”保障

### 3.1 格式对比

| 方案 | 保存 Windows 元数据（链接 / ADS / ACL / 硬链接） | 去重 | 压缩率 | 速度 | 备注 |
|---|---|---|---|---|---|
| **WIM（wimlib）** | ✅ 全部（reparse 点不解引用）【已核实】 | ✅ 全档按内容去重 | LZX 中等偏高，LZMS-solid 高 | 多线程；LZMS-solid 每线程约 640 MB 内存 | **默认推荐**。`wimverify` 校验每个 blob。可以用 7-Zip 15.12 及以上版本打开 |
| 7z（LZMA2） | 部分（`-snl` 符号链接、`-snh` 硬链接、`-sni` ACL） | ❌ | 高 | 慢 | 通用性好，但链接还原不如 WIM 稳 |
| tar + zstd（`--long=31 -T0`） | ❌（Windows 元数据丢失） | ❌ | 中等 | **最快** | 适合 Linux 或追求速度的场景 |
| DwarFS | 部分 | ✅ | 高 | 快 | 可用 WinFsp 只读挂载，可作为“压缩着玩”的扩展方向 |
| **CompactGUI / `compact /EXE:LZX`** | 原地透明压缩 | — | 0.5–0.9 | 读取几乎无损 | **另一种需求**：游戏保持“已安装”、可以直接玩、只是省空间。建议作为“轻量模式” |

**档位建议：**

- `fast`：WIM XPRESS
- `balanced`：WIM LZX（默认）
- `max`：WIM LZMS `--solid`（适合冷备份，解压较慢）

先跑一个小样本估算压缩率。估算值高于 0.95 时提示用户“压缩收益很低，建议只移动、不压缩”。

### 3.2 完整性链（保证成功率的关键）

1. **前置检查**：客户端进程（steam.exe、EADesktop.exe）和游戏进程都已退出；acf 的 `StateFlags == 4`，并且没有 `downloading/` 残留；目标盘空间 ≥ 预计归档大小 × 1.1。
2. **生成哈希清单**：逐文件 xxh3-128 或 BLAKE3，连同大小和 mtime。
3. **捕获**：`wimcapture <dir> <file>.wim --compress=LZX --check --threads=N`
4. **校验**：先跑 `wimverify`，再做抽样或全量解压比对哈希（全量最稳，可配置）。
5. **可选冗余**：`par2 create -r5`（5% 恢复数据），用来对付坏扇区或移动硬盘的位翻转。
6. **原子提交**：`vault.json` 写入临时文件再改名；状态机日志（journal）记录每一步，中断后可以续跑或回滚。
7. **只有前面全部成功后**，才执行隐藏或卸载（移走 acf，或调用官方卸载），然后删除原目录。
8. **恢复时**：空间检查 → 解压 → 哈希比对 → 回写客户端状态、注册表、链接、配置 → 重装服务 → 启动客户端。最后可选“验证完整性”作为兜底。

---

## 4. 驱动 / GPU 相关

| 项 | 位置 / 方法 | 策略 |
|---|---|---|
| NVIDIA 每游戏驱动配置（DRS） | 数据库 `C:\ProgramData\NVIDIA Corporation\Drs\nvdrsdb0.bin`（全局共用一个库）【社区来源】 | **不要整库覆盖**。用 NVIDIA Profile Inspector（开源）按游戏导出 `.nip`，恢复时导入；也可以用 NvAPI `NvAPI_DRS_*` 编程读写。配置按 exe 名匹配，卸载通常不会删除，但仍要备份 |
| NVIDIA DX / GL 着色器缓存 | `%LOCALAPPDATA%\NVIDIA\DXCache`、`GLCache`【待本机验证】 | 与驱动版本绑定，文件名是哈希，无法按游戏拆分 → **默认不备份**，可以再生 |
| D3D 着色器缓存 | `%LOCALAPPDATA%\D3DSCache` | 同上 |
| AMD | `%LOCALAPPDATA%\AMD\DxCache`、`DxcCache`、`VkCache`；Adrenalin 按游戏的配置 | 同上，配置项【待本机验证】 |
| Steam 着色器预缓存 | `steamapps/shadercache/<appid>` | 可选归档（按游戏分开，体积不大，恢复后免编译卡顿） |
| 每应用 GPU 选择 | `UserGpuPreferences` | 记录，恢复后回写 |
| RTSS / Afterburner 按 exe 的配置 | `RTSS\Profiles\<exe>.cfg` | 可选 |
| 反作弊内核驱动 | 服务注册 | 重跑厂商安装器（见第 2 节第 8 项） |
| 运行库（VC++ / DirectX / .NET） | 系统级 | 不归档。恢复后由 Steam installscript、EA Touchup 或 `_CommonRedist` 补装 |

---

## 5. 扫盘

- **Steam**：
  - 先读 `HKCU\Software\Valve\Steam\SteamPath`，再读 `libraryfolders.vdf`，得到所有库和 acf。
  - 再扫描所有固定盘，找 `*/steamapps/common/*` 中**没有 acf 的孤儿目录**（已卸载但文件残留的游戏，同样可以归档）。
- **EA**：
  - 注册表：Uninstall 项中 Publisher 含 Electronic Arts 的条目，以及 `EA Games` 键。
  - 扫盘：查找 `*/__Installer/installerdata.xml`。
  - 可选：用 GameFinder 解密 IS 文件做交叉核对。
- **加速**：NTFS 上可以直接读 MFT（Everything 的 `es.exe` 或 SDK），百万级文件只需几秒；没有的话就按目录深度限制遍历。
- **扫盘输出**：每个游戏的大小、上次游玩时间（acf 的 `LastPlayed` 或 localconfig）、估算压缩率、是否有外部链接或反作弊，用来给出“建议归档”排序。

---

## 6. 借助 Claude Code 等 agent 的方式

- **工具本身做成 CLI**：`gv scan --json`、`gv archive <id> --dry-run`、`gv restore <id> --to <path>`、`gv verify`、`gv doctor <id>`。所有破坏性步骤都由代码内的状态机执行，agent 只负责调用。
- **agent 适合的工作**：
  - 读取扫描结果，按策略挑选要归档的游戏（例如“90 天没玩且大于 50 GB”）。
  - 对 Ludusavi manifest 中**没有收录**的游戏，查 PCGamingWiki 补全配置和存档路径，写入本地 `custom manifest`。Ludusavi 支持用户自定义条目。
  - 恢复失败时读取 `doctor` 的输出，判断问题所在：EA 未识别、反作弊未装、路径改写等。
- 在仓库里放一份 `CLAUDE.md` 或 skill，写明“禁止绕过 CLI 直接删除游戏目录”“归档前必须执行 `--dry-run` 并展示给用户”。

---

## 7. 可直接复用的开源项目

| 项目 | 用途 | 复用方式 |
|---|---|---|
| [mtkennerly/ludusavi](https://github.com/mtkennerly/ludusavi) + [ludusavi-manifest](https://github.com/mtkennerly/ludusavi-manifest) | 存档 / 配置 / 注册表备份，数据来自 PCGamingWiki | 调用其 CLI 的 `--api` JSON 输出 |
| [wimlib](https://wimlib.net)（wimcapture / wimapply / wimverify） | 归档容器 | 调用 CLI，或通过 libwim 绑定 |
| [erri120/GameFinder](https://github.com/erri120/GameFinder)（.NET） | Steam / EA / GOG 等已安装游戏的发现，含 EA IS 解密 | 参考实现或直接引用（**注意许可证**） |
| [RevoLand/Steam-Library-Manager](https://github.com/RevoLand/Steam-Library-Manager)（MIT） | Steam / Origin / Uplay 游戏的移动与备份 | 参考它的 acf 和库处理逻辑；维护状态不明 |
| [IridiumIO/CompactGUI](https://github.com/IridiumIO/CompactGUI) | 原地透明压缩，带按游戏统计的压缩率数据库 | “轻量模式”，也可用其数据库预估压缩率 |
| [Orbmu2k/nvidiaProfileInspector](https://github.com/Orbmu2k/nvidiaProfileInspector) | NVIDIA 驱动配置导出 / 导入 `.nip` | 调用 CLI |
| [ValvePython/vdf](https://github.com/ValvePython/vdf) / [SteamDatabase/ValveKeyValue](https://github.com/SteamDatabase/ValveKeyValue) | 解析 acf / vdf | 库依赖 |
| Playnite 的 Steam / EA 库插件 | 发现与启动逻辑 | 参考 |
| par2cmdline | 冗余恢复数据 | 调用 CLI |

---

## 8. 风险与成功率评估

| 场景 | 预期成功率 | 主要风险 | 缓解 |
|---|---|---|---|
| Steam，同机同路径恢复 | 很高 | Steam 运行中改 acf 被覆盖 | 强制检查 Steam 进程已退出 |
| Steam，换库或换盘恢复 | 高 | 外部链接或注册表中的绝对路径失效 | 恢复时改写路径；必要时用“验证完整性”兜底 |
| Steam，归档后游戏有更新 | 高 | 需要下载差量 | 正常现象 |
| EA，原路径恢复 | 中到高 | EA app 没有自动识别 | 用“安装到同一目录”触发校验 |
| EA，换路径或换机 | 中 | IS 硬件绑定；授权需要重新激活 | 走 EA app 安装流程并选择该目录 |
| 带内核反作弊的游戏 | 中到高 | 服务未注册导致无法启动 | 记录服务信息，重跑安装器 |
| Denuvo 等 DRM | 高（同机） | 换硬件会消耗激活次数 | 与本工具无关，在文档中提示用户 |
| 云存档冲突 | — | 本地存档比云端旧 | 恢复前提示；Ludusavi 存档作为第二份 |

**最大的单点风险是“未校验就删除”**。第 3.2 节的流程把这个风险降到最低。

---

## 9. 实施路线（建议）

1. **P0（Steam MVP）**：扫描、WIM 归档、哈希校验、移走 acf、恢复；Python 实现 + wimlib CLI。用 2–3 个免费小游戏做端到端测试。
2. **P1**：接入 Ludusavi 和注册表导出；外部链接、快捷方式扫描与重建；localconfig 启动参数；NVIDIA `.nip`；PAR2。
3. **P2（EA）**：注册表 + installerdata.xml 发现；备份后调用官方卸载；恢复向导（自动化到“在 EA app 中选择目录”这一步）；反作弊服务处理。
4. **P3**：MFT 加速扫盘、策略化批量归档、CompactGUI 轻量模式、给 agent 用的 CLAUDE.md / skill、简单 GUI。

**真机验证清单**（标【待本机验证】的项）：

- DXCache 实际路径
- Steam 运行库的 HasRunKey 具体键名
- EA License 目录对离线启动的影响
- AMD 按游戏配置的存放位置
- EA app 当前版本是否已经新增“定位游戏”功能

---

### 参考来源

- Steam 备份与 acf 机制：[Steam Support FAQ](https://help.steampowered.com/faqs/view/4593-5CB7-DC3C-64F0)、[Steam 社区：备份如何工作](https://steamcommunity.com/discussions/forum/1/3819656934434018984)、[ghacks：移动 Steam 游戏](https://www.ghacks.net/?p=129706)、[MakeUseOf：Steam 不识别已安装游戏](https://www.makeuseof.com/steam-not-recognizing-installed-games-fix/)
- Steam installscript：[Steamworks Install Scripts](https://partner.steamgames.com/doc/sdk/installscripts)、[Common Redistributables](https://partner.steamgames.com/doc/features/common_redist)
- EA：[GameFinder wiki: EA Desktop](https://github.com/erri120/GameFinder/wiki/EA-Desktop)、[GameFinder 作者博客](https://erri120.github.io/posts/2023-01-18)、[EA 论坛：无法检测已安装游戏](https://forums.ea.com/discussions/ea-app-technical-issues-en/re-ea-desktop-app-cant-detect-already-installed-games/7489709)
- wimlib：[wimcapture man page](https://man.archlinux.org/man/wimcapture.1.en)
- Ludusavi：[ludusavi](https://github.com/mtkennerly/ludusavi)、[ludusavi-manifest](https://github.com/mtkennerly/ludusavi-manifest)
- Steam Library Manager：[README](https://github.com/RevoLand/Steam-Library-Manager/blob/master/README.md)
- CompactGUI 压缩率：[Wikipedia](https://en.wikipedia.org/wiki/CompactGUI)、[Neowin 实测](https://www.neowin.net/amp/free-app-based-on-official-microsoft-tech-saves-huge-windows-space-with-no-performance-loss/)
- NVIDIA DRS：[Tom's Hardware 论坛](https://forums.tomshardware.com/threads/nvidia-control-panel-settings-backup-does-importing-only-nvdrsdb0-bin-work-and-not-nvdrsdb1-bin.3765173)、[Profile Inspector (Chocolatey)](https://community.chocolatey.org/packages/nvidia-profile-inspector)
