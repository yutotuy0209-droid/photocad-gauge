# PhotoCAD Gauge

複数の写真から既存のCOLMAPで形状を復元し、現物の測定値でスケールを合わせ、CAD用の参照メッシュ（STL）を作るローカルCLIです。生成AI、クラウドAPI、写真アップロードは使いません。スケール調整とは別の寸法を使って、使ってよいメッシュか判断できます。

## Windowsで使う

1. Python 3.10以上と [COLMAP](https://colmap.github.io/install.html) を準備します。Windowsでは密なメッシュ復元用に、まず互換性のあるNVIDIA GPUとCUDA対応ビルドを推奨します。GPUがなくても既存メッシュの実寸補正（下記の scale）は動きます。
2. ターミナルでこのフォルダを開き、`py -m pip install -r requirements.txt`。Linux/macOSでは `py` を `python3` に読み替えます。
3. 物体を固定し、カメラを移動して高め・低めの2周を撮影。隣の写真にも同じ面が十分写るようにし、ズーム・焦点・露出は可能なら固定します。まず30〜60枚程度のJPEG/PNG/TIFFを写真だけの専用フォルダに置きます。HEICは変換してください。反射、透明、無地の物体は苦手です。装置の背景も復元され得るので、メッシュ上で物体以外を除去してください。
4. 実行例（work は未作成のフォルダ）:

   ```powershell
   py photocad.py scan photos work --colmap "C:\path\to\colmap.exe" --quality MEDIUM
   ```

   `work/scan.json` に登録写真数とメッシュ位置、`work/colmap.log` に処理ログが出ます。登録率は撮影不備の手がかりで、精度や被写体の全周復元を保証するものではありません。複数モデルや復元失敗を成功扱いしません。

5. PLYをBlender等で開き、キャリパーなどで測った**校正用区間**の両端座標と、**別の検証用区間**の両端座標をモデルの同じ座標系で控えます。例えばBlenderなら面上で対応点に近い頂点を選び、編集モードの N → アイテムで座標を読めます。例は校正用区間が20 mm、検証用区間が30 mm、許容誤差が0.5 mm。数字とパスは自身の計測で置き換えてください。

   ```powershell
   py photocad.py scale work/dense/0/meshed-poisson.ply fixture.stl --reference 0 0 0 2 0 0 20 --check 0 0 0 0 3 0 30 --tolerance-mm 0.5
   ```

   合格なら `fixture.stl` と `fixture.quality.json`。不合格ならJSONのみで、STLは生成しません。`--check` と `--tolerance-mm` を両方省いた場合は未検証として出力します。既存の出力は上書きしません。STLは単位を記録しないので、CADへの取り込み時に **mm** を選択してください。

## 何を検証できるか

- **校正用ではない別寸法の誤差**、外形寸法、三角形の数、閉じたメッシュかを記録します。
- これは荷重解析や機械加工に直接使える精密CADソリッドではありません。STLは参照形状で、穴径・平面・円筒などが必要な場合はCADで再構成してください。1区間が合っても、形状全体の精度は保証されません。精度が必要な実験では、別軸・別位置でも測り、再撮影で再現性を確認してください。
- Poissonメッシュで写っていない部分に面が張られる場合があります。そこは実測と扱わないでください。
- 自動テストはローカルの合成形状で実寸、失敗時の抑止、上書き防止、登録写真の集計を検証します。実写から密なメッシュまでのGPU試験、Windows実機、CAD画面検証は未実施です。

```sh
python -m unittest -v
```

参考: [COLMAP CLI](https://colmap.github.io/cli.html) / [出力形式](https://colmap.github.io/format.html)
