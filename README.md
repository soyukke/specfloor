# specfloor

Windows ゲームの Steam ストア向け動作環境を、開発 PC での計測から下書きします。オフラインで動作し、MIT ライセンスで配布します。

Draft Steam store requirements for a Windows game from a capture on your development PC. Runs offline and is distributed under the MIT license.

## はじめ方 / Quick start

1. GitHub Releases で **specfloor-win64.zip** を取得し、Windows 10/11 x64 で展開します。

   Download **specfloor-win64.zip** from GitHub Releases and extract it on Windows 10/11 x64.
2. Windows デスクトップでゲームの EXE を **drop-game-here.bat** にドロップし、高負荷のシーンをプレイします。

   Drop the game EXE onto **drop-game-here.bat** on the Windows desktop and play a demanding scene.
3. 計測後に開くレポートで **日本語 / English** を選び、最低・推奨欄をコピーします。

   Choose **日本語 / English** in the report and copy the Minimum and Recommended blocks.

標準設定はウォームアップ 10 秒、計測 30 秒です。計測後に、このツールが起動したゲームと子プロセスを閉じます。管理者としてターミナルを開くと ETW の表示 FPS を取得します。フレームを取得できない場合は体感 FPS を入力します。Enter のみなら 60 FPS の仮定として記録されます。

The defaults are a 10-second warmup and a 30-second capture. specfloor closes the game and child processes it launched. In an elevated terminal it captures displayed FPS through ETW. When frame capture is unavailable, enter the FPS you observed, or press Enter to record a 60 FPS assumption.

~~~powershell
.\specfloor.exe run ".\My Game\Game.exe"
.\specfloor.exe run .\Game.exe --warmup 5 --duration 30 --fps 60 --out-dir .\results --no-open
.\specfloor.exe run .\Game.exe --throttle-cpu-cores 4 --throttle-cpu-pct 50
~~~

| 出力 / File | 内容 / Contents |
| --- | --- |
| **specfloor-report.html** | コピー操作・推定根拠・注意点 / Copy controls, evidence, and limitations |
| **steam-requirements.txt** | 最低・推奨、日英のストア欄 / Minimum and Recommended store text in Japanese and English |
| **specfloor-result.json** | 静的解析・計測・推定値 / Static inspection, capture, and estimates |

省略時はカレントディレクトリに時刻付きフォルダを作ります。既存のレポートがある出力先は別のフォルダに変更してください。複数 GPU 搭載機で自動判定できないときは **--gpu "モデル名"** を指定してください。**--fps** は ETW が取得できないときに使われます。

The default output is a timestamped folder in the current directory. Choose a fresh destination when a report already exists. If adapter selection is ambiguous, pass **--gpu "model name"**. **--fps** supplies a fallback when ETW frame capture is unavailable.

> 出力例 / Example
>
> **Minimum · 1080p / 30 FPS**
>
> Memory: 4 GB RAM · Graphics: GeForce GTX 750 Ti · Storage: 2 GB

## 計測の範囲 / Interpreting results

- 1080p の最低 30／推奨 60 FPS が目標です。同じ解像度と設定で高負荷シーンを計測し、公開前に候補 PC で再検証してください。Steam Deck 欄はハードウェアの概算です。SteamOS と Proton での動作は別途確認してください。

  Targets are 1080p at 30 FPS minimum and 60 FPS recommended. Capture demanding gameplay at the target settings and test candidate PCs before publishing. The Steam Deck section compares modeled hardware resources. Verify SteamOS and Proton compatibility separately.
- GPU は ETW のフレーム単位 GPU 稼働時間を優先し、得られなければ WDDM エンジン使用率と FPS から見積もります。ETW は GPU 稼働時間の 75／90 パーセンタイルと 10%／20% の余裕を使います。WDDM でも低負荷と確認できた場合は、瞬間ピークを使った推定を上限にします。専用 VRAM の割り当てと検出 API も候補の選定に使います。CPU 制限をかけた計測では CPU 候補が保留になります。

  The GPU model prefers per-frame GPU busy time, with WDDM engine utilization and FPS as a fallback. The ETW model uses 75th- and 90th-percentile GPU busy time with 10% and 20% headroom for Minimum and Recommended, respectively. For low-load captures corroborated by WDDM, it caps the estimate using peak occupancy. It also filters candidates by observed dedicated VRAM allocation and detected APIs. CPU-throttled captures suppress the CPU candidate.
- API と ISA は PE／Mach-O 静的解析の手がかりです。Steam Hardware Survey の値は性能表対応 GPU と Windows CPU コア数の別々の割合です。

  PE and Mach-O API/ISA findings are static clues. Survey percentages report profiled GPUs and Windows CPU core counts separately. [Steam Hardware Survey](https://store.steampowered.com/hwsurvey/)

## 開発 / Development

~~~sh
kugi sync
kugi exec -- just ci
KIZU_MINGW_ROOT="$LLVM_MINGW_ROOT" kugi exec -- just dist-win64
~~~

llvm-mingw 20261020 UCRT でビルドを検証しています。**dist-win64** は固定 SHA-256 の PresentMon コンソール版を同梱します。ビルド時に取得するか、既に取得済みなら **SPECFLOOR_PRESENTMON** にファイルを指定できます。実行時にダウンロードは行いません。配布物は **target/dist/specfloor-win64.zip** です。

The Windows build was tested with llvm-mingw 20261020 UCRT. **dist-win64** bundles the pinned PresentMon console executable. Build-time fetching can be skipped by setting **SPECFLOOR_PRESENTMON** to the verified file. The CLI and reports require no network access. The archive is **target/dist/specfloor-win64.zip**.

**inspect**、**measure**、**estimate**、**frames** も個別に実行できます。**estimate --report-dir** で既存の計測からレポート一式を生成します。

The **inspect**, **measure**, **estimate**, and **frames** commands are also available individually. Use **estimate --report-dir** to generate the report bundle from an existing capture.
