# specfloor

Windows ゲームの最低・推奨動作環境を開発機の計測から見積もる、オフライン CLI。MIT ライセンス。

```sh
kugi sync
kugi exec -- just ci
target/specfloor inspect ./game-build
target/specfloor estimate ./game-build run.measurement.json --gpu "GeForce RTX 4070 Ti SUPER"
target/specfloor estimate ./game-build run.measurement.json --format ja
target/specfloor frames frame-ms.txt
```

Windows x64 ビルドは Kizu 0.24.0 と llvm-mingw を使う。`KIZU_MINGW_ROOT` に llvm-mingw の展開先を指定して `kizu build --target native --triple x86_64-windows-gnu --opt -o target/specfloor.exe .` を実行し、`scripts/measure.ps1` と `scripts/WindowsJob.cs` を実行ファイルの隣に置く。ゲームが表示される Windows デスクトップから実行する。

```powershell
target/specfloor.exe measure --exe ./game-build/Game.exe --warmup 10 --duration 30 --output run.measurement.json
target/specfloor.exe measure --exe ./game-build/Game.exe --pid 1234 --duration 30
target/specfloor.exe measure --exe ./game-build/Game.exe --duration 30 --throttle-cpu-cores 4 --throttle-cpu-pct 50
```

- `inspect` は論理ファイルサイズの合計に 20% を加えて 10 進 GB に切り上げる。PE の通常・遅延インポートと Mach-O の各スライスを調べる。API とエンジンはファイルから得られた手がかり。SIMD フラグはコード領域の限定的なバイトパターン候補で、間接呼び出しや CPU ディスパッチ後の実行経路までは判定できない。必須 ISA が分かっている場合は `estimate --isa sse42|avx|avx2` を指定する。
- `measure` は対象ツリーの Private Bytes、Working Set、WDDM 専用 VRAM、最も忙しい GPU エンジン、CPU スレッド負荷をサンプリングする。WDDM の対象カウンターが得られなければ `null`。アタッチは読み取り専用で、終了時は対象をそのまま維持する。起動モードは Job Object で子プロセスを所有し、終了時にツリーを停止する。CPU 制限は論理プロセッサ数と Job のハードキャップで、GPU クロックには書き込まない。
- `estimate` は 1080p 30／60 FPS を目標に、相対性能の初期係数と 20%／35% のマージンで候補を出す。最低 RAM は Working Set、推奨 RAM は Working Set と Private Bytes の大きい方に、OS 分と余裕を足す。FPS が不明なら CPU/GPU 候補を保留する。`--assume-fps 60` で暫定推定できる。複数 GPU 搭載機では、ゲームに使われた GPU を `--gpu` で指定する。同じ計測区間・対象で採取したフレーム間隔があれば、ミリ秒を1行に1つ並べて `--frame-times frame-ms.txt` で渡せる。`frames` は平均 FPS、最長間隔、33.33 ms 超の件数を出す。ストア欄は `--format en` または `--format ja`。解像度、画質設定、後半の高負荷シーン、フレーム時間、候補実機での動作は別途確認する。
- 調査カバー率は 2026 年 11 月の GPU 調査で性能表に対応する機種の合計と、Windows の CPU コア数分布を個別に表示する。Deck 比較はハードウェアの概算。 [GPU 調査](https://store.steampowered.com/hwsurvey/videocard/)・[CPU 調査](https://store.steampowered.com/hwsurvey/cpus/)
- TLC はプロセスの Job への原子的な所属と Windows のハンドル解放を前提に、正常終了・失敗・タイムアウト・キャンセル・クラッシュを有限状態で検査する。

自作の合成テストでは PE32/PE32+、遅延インポート、Fat Mach-O、推定 JSON と日英出力を確認。Windows 実機では自作ゲームのタイトル画面で論理 4 プロセッサ・50% の CPU 制限を検証し、ETW の約 23 秒で表示間隔 33.33 ms 超は 0 件だった。
