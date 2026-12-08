# specfloor

Windows ゲームを計測して Steam ストア向けの最低・推奨動作環境を下書きします。実行時はオフラインで動作します。<br>
Measure a Windows game and draft its Minimum and Recommended Steam store requirements. Runs offline.

## GUI で使う / Quick start

1. Releases から **specfloor-win64.zip** を入手し、Windows 10/11 x64 で展開します。**Specfloor UI.exe** をダブルクリックします。<br>
   Extract **specfloor-win64.zip** from Releases and double-click **Specfloor UI.exe**.
2. **ゲームの .exe を選ぶ** → **30 秒で計測する** を押し、代表的な高負荷シーンをプレイします。<br>
   Select the game executable, start the 30-second capture, and play a representative demanding scene.
3. **日本語 / English** を切り替え、最低・推奨欄を Steamworks にコピーします。HTML レポートも保存できます。<br>
   Select **日本語 / English** and copy the Minimum and Recommended blocks. You can also save the HTML report.

標準はウォームアップ 10 秒と計測 30 秒です。計測終了・中止時は起動したゲームを閉じます。管理者として起動すると ETW で表示 FPS を取得します。取得できない場合は詳細設定の入力値を、空欄なら 60 FPS の仮定を使います。<br>
The defaults are a 10-second warmup and 30-second capture. Finishing or cancelling closes the game launched for capture. Run as administrator to collect displayed FPS via ETW. If unavailable, specfloor uses the supplied FPS or assumes 60 FPS.

## AI エージェントで即検証する / Verify with a coding agent

Claude Code、Codex、Cursor などにこのリポジトリを読ませ、対話型 Windows デスクトップで次を実行してください。<br>
Give your agent this repository and run the following from an interactive Windows desktop.

~~~powershell
.\specfloor.exe run .\Game.exe --duration 30 --no-open
~~~

標準出力の `Output:` が成果物フォルダです。`--out-dir DIR` で指定できます。`--no-open` はブラウザ起動と FPS の対話入力を省略します。<br>
Read the `Output:` line for the output folder, or pass `--out-dir DIR`. `--no-open` skips opening the report and prompting for FPS.

| File | Contents |
| --- | --- |
| `specfloor-result.json` | `schema: 1`、`inspection`（ビルド容量・検出 API / ISA）、`measurement`（ピーク値・サンプル・取得不能は `null`）、`estimate.minimum` / `estimate.recommended` と `estimate.fps_basis` |
| `steam-requirements.txt` | 日英のストア欄 / Store text in Japanese and English |
| `specfloor-report.html` | コピー、診断、Steam ユーザーカバー率、Steam Deck 比較、計測根拠 / Copy controls, diagnosis, Steam coverage, Deck comparison, and evidence |

推定目標は 1080p の最低 30／推奨 60 FPS です。公開前に候補 PC と Steam Deck で動作を確認してください。<br>
Estimates target 1080p at 30 FPS minimum and 60 FPS recommended. Validate on candidate PCs and Steam Deck before publishing.

## ソースからビルド＆検証 / Build and verify

~~~sh
kugi sync && kugi exec -- just ci
KIZU_MINGW_ROOT="$LLVM_MINGW_ROOT" kugi exec -- just dist-win64
~~~

配布物は **target/dist/specfloor-win64.zip** です。Win64 ビルドには llvm-mingw UCRT が必要です。固定 SHA-256 の PresentMon をビルド時に同梱します。`SPECFLOOR_PRESENTMON` で取得済みのファイルを指定できます。<br>
The archive is **target/dist/specfloor-win64.zip**. The Win64 build requires llvm-mingw UCRT and bundles a SHA-256-pinned PresentMon. Set `SPECFLOOR_PRESENTMON` to use a predownloaded copy.

[MIT License](LICENSE)
