# exif-renamer

[English](README.md) | 繁體中文

一個在 macOS 上執行的本機命令列工具，依照每個檔案內嵌的拍攝時間，把照片和影片
重新命名為 `YYYY-MM-DD_HHMMSS_NN.<ext>`。它可以直接在原資料夾裡改名，也可以把
多個資料夾整併到同一個目的地資料夾，而且絕不覆蓋任何檔案。

```text
IMG_1234.HEIC  ->  2026-05-03_143025_00.heic
DSC00421.ARW   ->  2026-05-03_151002_00.arw
DSC00421.JPG   ->  2026-05-03_151002_00.jpg
```

## 功能

- iPhone、相機和通訊軟體下載的媒體檔，統一用同一套命名規則，依拍攝時間排序。
- 副檔名一律小寫，`.jpeg` 統一改成 `.jpg`。
- RAW + JPG 成對檔案，以及 iPhone 原況照片（Live Photo，靜態照片 + `.mov`）
  會使用相同的編號。
- 原地改名模式可一次處理一個或多個資料夾；整併模式則把檔案集中到一個目的地，
  預設搬移，也可以改成複製。
- 整併時會跳過內容完全相同的重複檔（先比大小，再比 SHA-256 雜湊值）。
- 可用 `--dry-run` 預覽，每次實際執行都會留下改名紀錄（rename log），重複執行
  也不會再動到已經改好名的檔案。

## 系統需求

- macOS
- Python 3.13
- [uv](https://docs.astral.sh/uv/)
- [ExifTool](https://exiftool.org/)，用 Homebrew 安裝：

  ```sh
  brew install exiftool
  ```

  沒有安裝時，工具會停止並顯示 `exiftool was not found on PATH. Install it
  with: brew install exiftool`。

## 安裝

在這個 repository 的 clone 裡安裝 `exif-renamer` 指令：

```sh
uv tool install .
```

或是不安裝，直接在專案裡執行：

```sh
uv sync
uv run exif-renamer --help
```

## 使用方式

```text
exif-renamer [-h] [-o DEST] [--copy] [-r] [--dry-run]
             [--assume-video-local] [--fallback-mtime]
             directory [directory ...]
```

建議每次都先用 `--dry-run` 預覽：不會改動磁碟上的任何檔案，也不會寫入紀錄。

### 原地改名

每個資料夾在原地改名，各自有獨立的 `_NN` 編號：

```sh
exif-renamer ~/Pictures/trip --dry-run
exif-renamer ~/Pictures/trip ~/Pictures/party
exif-renamer ~/Pictures/2026 -r
```

### 整併到一個資料夾

加上 `-o` 時，所有來源資料夾的媒體檔都會搬到同一個目的地，並跟目的地裡原有的
檔案共用同一套 `_NN` 編號：

```sh
exif-renamer ~/Downloads/iphone /Volumes/SD/DCIM -r -o ~/Pictures/2026 --dry-run
exif-renamer ~/Downloads/iphone /Volumes/SD/DCIM -r -o ~/Pictures/2026 --copy
```

### 選項

| 選項 | 說明 |
| --- | --- |
| `directory` | 一個或多個來源資料夾。 |
| `-o`, `--output DEST` | 把所有來源的媒體檔搬到 `DEST`（實際執行時會自動建立）。 |
| `--copy` | 改用複製而不是搬移；必須搭配 `-o`。來源檔案維持原狀。 |
| `-r`, `--recursive` | 一併處理所有非隱藏的子資料夾。 |
| `--dry-run` | 只預覽，不做任何改動。 |
| `--assume-video-local` | 把影片中沒有時區的 QuickTime 日期當作當地時間，而不是 UTC。 |
| `--fallback-mtime` | 缺少拍攝時間時，改用檔案的修改時間（mtime）。 |

## 檔名怎麼決定

### 檔名格式

`YYYY-MM-DD_HHMMSS_NN.<ext>`，例如 `2026-05-03_143025_00.jpg`。

- 一定會有 `_NN`，從 `_00` 開始。只有不同的拍攝剛好落在同一秒時才會往上加
  （`_01`、`_02`，需要時可以一路到 `_100`）。
- 副檔名改成小寫，`.jpeg` 改成 `.jpg`；其他副檔名維持原本的寫法（`.tif` 還是
  `.tif`，`.tiff` 還是 `.tiff`）。

### 拍攝時間

採用第一個有效的 tag：

- 照片：`EXIF:DateTimeOriginal`、`EXIF:CreateDate`、`XMP:DateTimeOriginal`。
- 影片：`Keys:CreationDate`、`QuickTime:CreationDate`（只在帶有明確時區時採用）、
  `EXIF:DateTimeOriginal`、`QuickTime:DateTimeOriginal`、
  `QuickTime:CreateDate`、`QuickTime:MediaCreateDate`、
  `QuickTime:TrackCreateDate`。

空白、全為零（`0000:00:00 00:00:00`）或無效的日期都會被略過。

### 時區

- 帶有時差的日期（例如 `+08:00`）維持記錄當下的當地時間，所以出國拍的照片會用
  當地時間命名。
- 以 `Z` 結尾的日期（UTC）會換算成這台 Mac 的時區。
- 影片中沒有時區的 `QuickTime:CreateDate`、`MediaCreateDate`、
  `TrackCreateDate` 會被當作 UTC（手機就是這樣寫入的），再換算成這台 Mac 的
  時區。如果相機在這些欄位寫的是當地時間，請加上 `--assume-video-local`。
- 其他沒有時區的日期（照片的 EXIF/XMP、`QuickTime:DateTimeOriginal`）照原本
  的時間使用。

已知限制：被通訊軟體重新轉檔的影片，記錄的是轉檔時間而不是原始拍攝時間；只有
UTC 時間的影片，一律換算成這台 Mac 目前的時區。

### 缺少拍攝時間

沒有可用拍攝日期的檔案會被跳過，並列為 `skipped (missing metadata)`。加上
`--fallback-mtime` 時，改用檔案系統的修改時間（適合處理被移除 EXIF 的 LINE
照片和影片）。工具絕不會從檔名猜日期。

### 成對檔案與編號

- 同一個資料夾裡、檔名主體（stem，不分大小寫）相同的檔案會配成一對：
  - 在同一秒拍攝的 RAW + JPG（或其他格式組合）共用一個 `_NN`。
  - 原況照片的靜態照片（`.heic`、`.heif`、`.jpg`、`.jpeg`）和 `.mov`，在 Apple
    `ContentIdentifier` 相同時配對；沒有互相衝突的 identifier 時，相差 3 秒以內
    也會配對。`.mov` 會沿用靜態照片的時間和編號。
- 檔名主體相同、副檔名正規化後也相同的檔案（例如 `IMG_0001.JPG` 和
  `IMG_0001.jpeg`），會分到不同的編號。
- 同一秒內的不同拍攝，依序按次秒時間（`SubSecTimeOriginal`）、原始檔名、相對
  路徑排序。
- 已經是正確檔名的檔案維持不變並保留編號，所以再執行一次不會有任何變動。

## 整併模式

- 所有來源跟 `DEST` 裡原有的檔案共用同一套 `_NN` 編號，`DEST` 裡已經使用的
  檔名絕不會被拿來用。
- `DEST` 裡原有的其他檔案不會被動到；但如果 `DEST` 也被列為來源資料夾，它最上層
  的檔案會在原地改名，其他來源再加進來。
- 如果 `DEST` 位在遞迴處理的來源裡面（`exif-renamer trip -r -o
  trip/merged`），它不會被當作來源掃描。
- 結果是平面的：子資料夾結構不會在 `DEST` 裡重建。

### 重複檔

整併時，如果檔案內容跟 `DEST` 裡的某個檔案，或同一次執行中的另一個檔案完全
相同，就會被跳過並顯示
`skipped (duplicate): <path> (same as <kept file>)`。

- 先比較檔案大小，大小相同時才計算 SHA-256。
- 保留哪一份的優先順序：`DEST` 裡原有的檔案，其次是有真實拍攝時間的檔案（勝過
  `--fallback-mtime` 的檔案），再來是拍攝時間較早的，接著比相對路徑，最後比
  絕對路徑。
- 重複檔不佔用編號，也絕不會被刪除；搬移模式下它會留在原本的來源資料夾。
- 成對檔案中有一個是重複檔時，剩下的那個檔案沿用這一對的時間；保留那份的編號
  底下的檔名沒被使用時就用那個編號，否則改用下一個空的編號。

原地改名模式永遠不會跳過重複檔。

## 支援格式

- 照片：`.jpg`、`.jpeg`、`.heic`、`.heif`、`.png`、`.webp`、`.tif`、`.tiff`、
  `.dng`、`.cr2`、`.cr3`、`.arw`、`.nef`、`.raf`、`.orf`、`.rw2`、`.pef`、
  `.srw`
- 影片：`.mov`、`.mp4`、`.m4v`、`.3gp`、`.mts`、`.m2ts`、`.avi`、`.mkv`
- 附屬檔（sidecar）：`.aae` 和 `.xmp` 永遠不會被改名。處理過的檔案如果在同一個
  資料夾裡有附屬檔（檔名主體相同，或是 `<原始檔名>.xmp`），會列為
  `sidecar not renamed: <sidecar> (media: <file>)`。

其他檔案一律略過，計入 `ignored`。

## 安全機制

- 絕不覆蓋既有檔案。只改大小寫或互相交換檔名的改名，會先經過同一個資料夾裡的
  暫存檔名。
- 跨磁碟區的搬移和所有複製，都會先寫入 `DEST` 裡的暫存檔，再改成正式檔名，
  完成之後才刪除被搬移的來源檔。複製時會保留來源檔的修改時間。
- 遇到嚴重的 I/O 錯誤（磁碟已滿、超過配額、唯讀磁碟區）會停止執行，剩下的檔案
  會被回報為未處理。
- 隱藏檔、AppleDouble `._*` 檔和符號連結（symbolic link）一律略過，也不會進入
  隱藏資料夾或符號連結的資料夾。
- 加上 `-r` 時，不會進入應用程式資料庫（例如 `.photoslibrary`、`.aplibrary`、
  `.imovielibrary`、`.fcpbundle`），並列為 `skipped (library)`。來源或 `DEST`
  位在這類資料庫裡面時會直接拒絕執行。
- 絕不刪除任何東西：重複檔、被跳過的檔案、清空的資料夾都一樣。
- 在改動任何檔案之前，會先檢查所有來源和輸出路徑。

## 輸出與結束碼

每個改動印成一行，並標示所用的模式：

```text
[in-place, dry-run] /Users/you/Pictures/trip/IMG_0001.HEIC -> /Users/you/Pictures/trip/2026-05-03_143025_00.heic
[move] /Volumes/SD/DCIM/DSC00421.ARW -> /Users/you/Pictures/2026/2026-05-03_151002_00.arw
```

接著列出被跳過的檔案、附屬檔警告和摘要。原地改名時：

```text
Summary: 2 renamed, 1 unchanged, 1 skipped (missing metadata), 3 ignored, 0 errors
```

整併時：

```text
Summary: 5 moved, 0 renamed, 0 unchanged, 1 skipped (missing metadata), 2 skipped (duplicate), 0 ignored, 0 errors
```

加上 `--dry-run` 時，數量會寫成 `would rename`、`would move` 或 `would copy`。
錯誤會輸出到標準錯誤（stderr），格式為 `error: <path>: <message>`；改名或搬移、
複製失敗時則是 `error: <source> -> <target>: <message>`。

| 結束碼 | 意義 |
| --- | --- |
| `0` | 成功，包含 dry run 和有檔案被跳過的情況。 |
| `1` | 發生任何錯誤：無法讀取的檔案或資料夾、改名或搬移失敗、找不到 `exiftool`，或無法寫入改名紀錄。 |
| `2` | 參數無效：來源不是資料夾、`--copy` 沒有搭配 `-o`、輸出路徑是既有的檔案，或路徑位在應用程式資料庫裡面。 |

## 改名紀錄

每次實際執行（`--dry-run` 不會）都會寫一個 CSV 檔到
`~/Library/Logs/exif-renamer/YYYYMMDD-HHMMSS.csv`，並印出它的路徑：

```text
operation,source,target
rename,/Users/you/Pictures/trip/IMG_0001.HEIC,/Users/you/Pictures/trip/2026-05-03_143025_00.heic
```

- `operation` 是 `rename`、`move` 或 `copy`；路徑都是絕對路徑。
- 只記錄已完成的操作，每完成一個就寫入一列，所以中途停止的執行也會列出所有
  已經改動的檔案。
- 如果無法建立紀錄檔，會在動到任何檔案之前就停止執行。
- 這份紀錄是手動復原用的；沒有自動復原（undo）指令。

## 開發

| 工作 | 指令 |
| --- | --- |
| 同步環境 | `uv sync` |
| 執行 CLI | `uv run exif-renamer` |
| 執行測試 | `uv run pytest` |
| 建置 | `uv build` |
