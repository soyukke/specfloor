# specfloor

Windows ゲームを計測して Steam ストア向けの最低・推奨動作環境を下書きします。実行時はオフラインで動作します。<br>
Measure a Windows game and draft its Minimum and Recommended Steam store requirements. Runs offline.

> [!WARNING]
> **開発初期のため、まだまだ問題・未対応ケースがあります / Early release — known issues & limitations**
>
> 環境やゲームの作りによっては正しく動かない・推定が大きくブレる場合があります。動かなかったゲームやエラーは [Issues](https://github.com/soyukke/specfloor/issues) で報告いただけると順次修正します。<br>
> This tool is still early and has known gaps. Some games or setups may fail to capture or produce inaccurate drafts. Please report failures in [Issues](https://github.com/soyukke/specfloor/issues).
>
> - **管理者として起動してください（または計測後に体感 FPS を入力）**: **Specfloor UI.exe** を管理者として起動すると ETW（PresentMon）で表示 FPS を自動計測します。非管理者の場合は GUI の「管理者として再起動」を押すか、計測後の結果画面で **体感 FPS** を入力して再プレイなしで再計算できます。<br>
>   **Run as Administrator (or enter FPS after capture)**: Running as administrator enables ETW (PresentMon) FPS capture. Without admin rights, click "Restart as Administrator" in the GUI or enter your observed FPS on the results screen to re-estimate without replaying.
> - **Steam 連携ビルド・ランチャー経由のゲーム**: `.exe` を直接開くと Steam 側で起動し直すゲームは、起動後に GUI が自動で再起動プロセスを検出してワンクリック計測を案内します。手動で「起動中のゲームから選ぶ」（または CLI の `--pid <PID>`）でアタッチ計測することもできます。<br>
>   **Steam-restarting / launcher games**: When a game relaunches through Steam, the GUI automatically detects the running window and offers 1-click attach capture. You can also choose **"Attach to running game"** (or pass `--pid <PID>` in the CLI).
> - **未対応ハードウェアあり**: 現在は CPU 85 機種・GPU 106 機種（主要デスクトップ＋主要ノート PC GPU / iGPU）に対応し、Steam 貼付欄には Intel / AMD（CPU）および NVIDIA / AMD（GPU）を併記します。未登録の機種ではレポート上に検出された機種名を表示します（順次拡大中）。<br>
>   **Partial hardware coverage**: Currently recognizes 85 CPUs and 106 GPUs (major desktop + laptop GPUs and iGPUs) and outputs Intel / AMD CPU and NVIDIA / AMD GPU pairs for Steamworks. Unlisted hardware is shown explicitly on the report so you can report it via Issues.
> - **Windows SmartScreen 警告について**: 配布バイナリは未署名のため、初回実行時に「Windows によって PC が保護されました」と表示される場合があります。「詳細情報」→「実行」で起動できます（ソースからビルドすることも可能です）。<br>
>   **Windows SmartScreen notice**: Release binaries are unsigned, so Windows may show a SmartScreen prompt on first launch ("More info" → "Run anyway", or build from source).
> - **スクリーニング用の下書きです**: アンチチート・管理者要求ゲーム・一部フレーム上限／スピンウェイト実装では計測できないか過大・過小になる場合があります。公開前に必ず実機と Steam Deck で検証してください。<br>
>   **Screening draft only**: Anti-cheat, elevated games, or spin-wait frame caps may fail or skew results. Always verify on candidate hardware and Steam Deck before publishing.

## GUI で使う / Quick start

1. Releases から **specfloor-win64.zip** を入手し、Windows 10/11 x64 で展開します。**Specfloor UI.exe** をダブルクリックします。<br>
   Extract **specfloor-win64.zip** from Releases and double-click **Specfloor UI.exe**.
2. **ゲームの .exe を選ぶ** → **計測を始める** を押し、普段どおりにプレイします。ゲームを閉じるか **計測を終えて結果を見る** を押すと、結果が表示されます。<br>
   Select the game executable and start measuring. Play normally, then close the game or select **計測を終えて結果を見る** to see the results.
3. **日本語 / English** を切り替え、最低・推奨欄を Steamworks にコピーします。HTML レポートも保存できます。<br>
   Select **日本語 / English** and copy the Minimum and Recommended blocks. You can also save the HTML report.

GUI の安全上限は 30 分です。手動完了・中止・上限到達時は計測のために起動したゲームも閉じます。**中止** は結果を保存せず準備画面に戻ります。管理者として起動すると ETW で表示 FPS を取得します。取得できない場合は詳細設定の手動 FPS を使えます。<br>
Interactive captures have a 30-minute safety limit. Finishing manually, cancelling, or reaching the limit closes the launched game. **中止** cancels and returns to setup without saving a result. Run as administrator for ETW displayed FPS or enter your observed FPS in the advanced settings.

## AI エージェントで即検証する / Verify with a coding agent

Claude Code、Codex、Cursor などにこのリポジトリを読ませ、対話型 Windows デスクトップで次を実行してください。<br>
Give your agent this repository and run the following from an interactive Windows desktop.

~~~powershell
.\specfloor.exe run .\Game.exe --duration 30 --no-open
~~~

固定時間を使うと、ウォームアップ後に指定秒数を計測します。ゲームを閉じるまで待つ場合は `--duration 30` を `--until-exit --max-duration 1800` に置き換えます。ランチャーがゲームを別プロセスで開き直した場合は、起動済みの本体 `.exe` と `--pid PID` を指定できます。<br>
Use a fixed duration for timed automation or replace `--duration 30` with `--until-exit --max-duration 1800` to wait for the game to close. If a launcher opens the game as a separate process, pass the running game's executable and `--pid PID`.

`--until-exit` は可視のゲーム画面と描画データを必要とします。GPU 計測ができない環境で意図的にテストする場合は、`run` または `measure` に `--etw off` を指定すると、可視サンプルだけで計測を完了できます。<br>
`--until-exit` requires visible-window samples and rendering evidence. For intentional testing without GPU telemetry, pass `--etw off` to `run` or `measure` to require visible-window samples only.

標準出力の `Output:` が成果物フォルダです。`--out-dir DIR` で指定できます。`--no-open` はブラウザ起動と FPS の対話入力を省略します。<br>
Read the `Output:` line for the output folder, or pass `--out-dir DIR`. `--no-open` skips opening the report and prompting for FPS.

| File | Contents |
| --- | --- |
| `specfloor-result.json` | `schema: 1`、`inspection`（ビルド容量・検出 API / ISA）、`measurement`（ピーク値・サンプル・取得不能は `null`）、`estimate.minimum` / `estimate.recommended` と `estimate.fps_basis` |
| `steam-requirements.txt` | 日英のストア欄 / Store text in Japanese and English |
| `specfloor-report.html` | コピー、診断、Steam ユーザーカバー率、Steam Deck 比較、計測根拠 / Copy controls, diagnosis, Steam coverage, Deck comparison, and evidence |

推定目標は 1080p の最低 30／推奨 60 FPS です。1080p 以外の解像度で計測した場合はクライアント領域の画素数から 1080p 換算を行います。`Binaries\Win64` や `bin\x64` 配下の `.exe` を指定した場合も、ゲーム本体のルートフォルダ容量を自動検出します。公開前に候補 PC と Steam Deck で動作を確認してください。<br>
Estimates target 1080p at 30 FPS minimum and 60 FPS recommended. Captures at other client resolutions are normalized to 1080p, and nested executables under folders such as `Binaries\Win64` or `bin\x64` resolve to the game root for storage sizing. Validate on candidate PCs and Steam Deck before publishing.

RAM は Working Set のピークに余裕率（最低 20%、推奨 35%）を加え、Private Commit のピークと比較します。大きい方に OS などの 2 GiB を加えて既定の容量ティアに切り上げます。Private Commit は RAM とページファイルが裏付けるコミット容量の目安です。<br>
RAM sizing takes the larger of peak Working Set with headroom (20% Minimum, 35% Recommended) and peak Private Commit, adds 2 GiB for the OS and background use, and rounds up to a standard tier. Private Commit indicates the demand for backing from RAM and the page file.

CPU 要求は持続負荷（スレッド使用率・実効スレッド数の P90）と ETW の `CPUBusy`（取得時）を優先して算出します。`CPUBusy` が取れない環境で最忙スレッドが 95% 以上になっても、GPU に余力があり、実測フレーム間隔の標準偏差が平均の 10% 以下で目標 FPS を満たす場合は、CPU 要求を計測ホストの性能以内に収めます。平均 FPS で 1% の許容差を設けています。<br>
CPU sizing prefers sustained P90 thread metrics and ETW `CPUBusy` when available. When `CPUBusy` is unavailable and the busiest thread is 95% or higher, GPU headroom and stable measured frame intervals (standard deviation within 10% of the mean, within 1% of the tier target or higher) bound CPU requirements by the measurement host.

## ソースからビルド＆検証 / Build and verify

~~~sh
kugi sync && kugi exec -- just ci
KIZU_MINGW_ROOT="$LLVM_MINGW_ROOT" kugi exec -- just dist-win64
~~~

配布物は **target/dist/specfloor-win64.zip** です。Win64 ビルドには llvm-mingw UCRT が必要です。固定 SHA-256 の PresentMon をビルド時に同梱します。`SPECFLOOR_PRESENTMON` で取得済みのファイルを指定できます。<br>
The archive is **target/dist/specfloor-win64.zip**. The Win64 build requires llvm-mingw UCRT and bundles a SHA-256-pinned PresentMon. Set `SPECFLOOR_PRESENTMON` to use a predownloaded copy.

[MIT License](LICENSE)
