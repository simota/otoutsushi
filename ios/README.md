# Otoutsushi for iOS

デスクトップ版で採譜した曲を iPhone／iPad で練習・閲覧するアプリです（SwiftUI、iOS 17 以降）。

## 構成

| パス | 内容 |
|---|---|
| `Otoutsushi.xcodeproj` | アプリと UI テスト（`scripts/generate_xcodeproj.py` で生成） |
| `OtoutsushiKit/` | 共通コア（Swift パッケージ、Foundation のみ）。Linux でもテスト可 |
| `App/Otoutsushi/` | SwiftUI アプリ（音声エンジン、画面、リソース） |
| `App/OtoutsushiUITests/` | XCUITest（サンプル曲で主要フローを確認） |
| `scripts/` | Python 版との参照出力生成・互換確認、Xcode プロジェクト生成 |

## ビルドと実行（Mac）

1. Xcode 16 以降で `ios/Otoutsushi.xcodeproj` を開く。
2. ターゲット Otoutsushi の Signing & Capabilities で Team を選ぶ（Bundle ID は仮に `com.otoutsushi.studio`）。
3. iPhone Simulator か実機で実行。空のライブラリの「サンプル曲で試す」（設定画面の「サンプル曲を追加」でも可）で、サンプル曲を追加して開けます。

```sh
# 共通コアのテスト（Mac / Linux）
cd ios/OtoutsushiKit && swift test
# アプリのビルドと UI テスト
xcodebuild test -project ios/Otoutsushi.xcodeproj -scheme Otoutsushi \
  -destination 'platform=iOS Simulator,name=iPhone 16' CODE_SIGNING_ALLOWED=NO
```

## 曲の受け渡し

- Mac → iPhone：デスクトップの保存先（`~/Library/Application Support/com.otoutsushi.studio/projects/`）の曲フォルダを iCloud Drive などに置き、アプリの「＋」→「曲のフォルダを取り込む」で選びます。参照される原音・分離音だけをコピーします。同じ曲を再度取り込むと更新されます。
- プレイリストを曲ごと：プレイリスト画面の「…」→「曲ごと書き出す」で、`playlist.json` と `songs/` を含むフォルダができます。受け取った側はアプリの「＋」→「プレイリストを取り込む」（デスクトップ版はサイドバーのプレイリスト欄の読み込みボタン）で選ぶと、曲がライブラリに入り、プレイリストが追加されます。デスクトップ版とiPhone版の間で同じ形式です。
- iPhone → Mac：「ファイル」アプリの「この iPhone 内」→「Otoutsushi」→「Songs」の曲フォルダを、デスクトップの保存先へ移します。iPhone で取り込んだ音声は未解析の曲として、デスクトップで採譜できます。

## 保守

- ソースを追加・削除したら `python3 ios/scripts/generate_xcodeproj.py`。
- `otoutsushi/text.py` を変えたら `python ios/scripts/generate_fixtures.py`（pydantic・pytest が必要）で参照出力を更新し、Swift 側を合わせます。
