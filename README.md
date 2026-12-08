# specfloor

Windows ゲームを計測して Steam ストア向けの最低・推奨動作環境を下書きします。実行時はオフラインで動作します。<br>
Measure a Windows game and draft its Minimum and Recommended Steam store requirements. Runs offline.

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

推定目標は 1080p の最低 30／推奨 60 FPS です。公開前に候補 PC と Steam Deck で動作を確認してください。<br>
Estimates target 1080p at 30 FPS minimum and 60 FPS recommended. Validate on candidate PCs and Steam Deck before publishing.

RAM は Working Set のピークに余裕率（最低 20%、推奨 35%）を加え、Private Commit のピークと比較します。大きい方に OS などの 2 GiB を加えて既定の容量ティアに切り上げます。Private Commit は RAM とページファイルが裏付けるコミット容量の目安です。<br>
RAM sizing takes the larger of peak Working Set with headroom (20% Minimum, 35% Recommended) and peak Private Commit, adds 2 GiB for the OS and background use, and rounds up to a standard tier. Private Commit indicates the demand for backing from RAM and the page file.

最忙スレッドが 95% 以上でも、GPU に余力があり、実測フレーム間隔の標準偏差が平均の 10% 以下で目標 FPS を満たす場合は、CPU 要求を計測ホストの性能以内に収めます。平均 FPS で 1% の許容差を設けています。旧形式の固定時間計測では、30／60／120 FPS の近傍をフレーム上限の手がかりにします。<br>
With a busiest thread at 95% or higher, GPU headroom and stable measured frame intervals can bound CPU requirements by the measurement host. Stability requires a standard deviation within 10% of the mean and a measured rate within 1% of the tier target or higher. Older fixed-duration captures use proximity to 30, 60, or 120 FPS as evidence of a possible cap.

## ソースからビルド＆検証 / Build and verify

~~~sh
kugi sync && kugi exec -- just ci
KIZU_MINGW_ROOT="$LLVM_MINGW_ROOT" kugi exec -- just dist-win64
~~~

配布物は **target/dist/specfloor-win64.zip** です。Win64 ビルドには llvm-mingw UCRT が必要です。固定 SHA-256 の PresentMon をビルド時に同梱します。`SPECFLOOR_PRESENTMON` で取得済みのファイルを指定できます。<br>
The archive is **target/dist/specfloor-win64.zip**. The Win64 build requires llvm-mingw UCRT and bundles a SHA-256-pinned PresentMon. Set `SPECFLOOR_PRESENTMON` to use a predownloaded copy.

[MIT License](LICENSE)
