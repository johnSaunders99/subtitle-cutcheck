# Subtitle Cutcheck

字幕已經輸出，但第二句疊到第一句、最後一句超出片尾，發布前要怎麼抓？把 UTF-8 SRT 和影片的精確總長交給這個離線檢查器。只讀字幕，不修改時間、不讀影片，也不上傳製作素材。

```sh
python -m subtitle_cutcheck examples/valid.srt --duration 00:00:08,000
# 3 cues | 3 valid intervals | 0 issues | passed
python -m subtitle_cutcheck examples/broken.srt --duration 00:00:08,000 --json
# 退出 1：cue 2 重疊、cue 3 時間倒置、cue 4 超出片尾。
```

需要 Python 3.11+，無第三方套件。請在專案目錄執行。`--duration` 必填，格式為 `HH:MM:SS,mmm`，且必須大於零；可從剪輯或媒體工具取得精確片長，不要四捨五入到整秒。

## 檢查內容

- 時碼必須是 `HH:MM:SS,mmm --> HH:MM:SS,mmm`，分鐘與秒數限 00–59；使用整數毫秒運算。
- 開始必須早於結束，字幕開始時間不得倒退；開始等於上一句結束不算重疊。
- 依時間排序檢查重疊，長字幕包住兩句短字幕也會被抓到。每個後開始的重疊 cue 列出一個相關 cue，不展開所有配對。
- 結束等於影片片長有效，超過才列為 `past_end`。
- 空檔、無效／重複序號、缺少時碼列與空字幕都會失敗。序號需為正整數且不重複，不要求從 1 連號。文字內出現「純數字序號＋完整時碼列」會標為 `missing_separator`，請確認 cue 之間有空白行；若它們確實是字幕文字，也需人工確認這項警示。

每項問題都有 1 起算的原始行號、cue 序號及穩定的 `code`。JSON 的 `cues` 是區塊總數，`timed_cues` 是成功解析且開始早於結束的區間數。支援 UTF-8 BOM、CRLF 和多行字幕文字；首版不接受時碼後的定位擴充欄位、WebVTT 或其他編碼，請先匯出為標準 UTF-8 SRT。

**退出碼：** 0＝全部通過；1＝字幕內容有問題；2＝參數、片長、編碼或檔案讀取錯誤。這是發布前的時碼檢查；字幕是否與人聲對齊，仍須試看。

## 為什麼首輪先做時碼閘門

本機原本只有空 Git 目錄。首版先完成能直接擋住發布錯誤的 CLI，而不是先做播放器或自動修復：後兩者需要更多素材與剪輯語意。用合成字幕驗證整數毫秒邊界、倒置、巢狀重疊、片尾越界、壞格式及只讀行為，再用 CLI 跑過通過與失敗範例。

```sh
python -m unittest discover -s tests -v
```

## 片尾留一點空白

```sh
python -m subtitle_cutcheck examples/valid.srt --duration 00:00:08,000 --end-margin-ms 200 --json
```

此例最後一句剛好到片尾，因此回報 `insufficient_end_margin`、退出 1。選擇這項改進，是為了在淡出或片尾切點前留出可設定的空白，而不改動字幕。`--end-margin-ms` 接受 0 到影片長度的整數毫秒；剛好提前指定時間結束有效，真正越過片尾仍只回報 `past_end`。未指定時預設為 0，原有判定不變；JSON 新增 `end_margin_ms` 記錄使用的門檻。

驗證以提前 199、200、201 ms 的合成字幕，確認 200 ms 門檻分別失敗、通過、通過，另以 CLI 檢查錯誤參數及既有片尾相等行為。

## 攔住一閃即逝的字幕

```sh
python -m subtitle_cutcheck examples/brief.srt --duration 00:00:02,000 --min-duration-ms 500 --json
```

此例顯示 499 ms，回報 `too_short`、退出 1。`--min-duration-ms` 接受非負整數毫秒；剛好等於門檻有效，預設 0 不新增限制。選擇這項改進，是為了在發布前找出短到容易漏看的 cue，而不是自動延長字幕、製造新重疊。JSON 記錄 `min_duration_ms`；無效／倒置區間仍先回報 `invalid_range`，其他 cue 可同時回報過短、重疊及片尾問題。這是使用者選定的顯示時間下限，不按字數推測閱讀速度。

測試以 499／500／501 ms 驗證 500 ms 門檻，也驗證預設不限制、原有片尾規則及 CLI 參數失敗。

## 字幕切換之間留足空白

```sh
python -m subtitle_cutcheck examples/short-gap.srt --duration 00:00:03,000 --min-gap-ms 100 --json
```

此例兩句之間只有 99 ms，回報 `gap_too_short`、退出 1。選擇空白時間檢查，是為了讓需要明顯字幕切換的製作規範可在發布前自動驗收，不修改字幕。`--min-gap-ms` 接受非負整數，剛好達標有效；預設 0 保留首尾相接可通過的行為。重疊仍只報 overlap，不重複當成空白不足；JSON 記錄門檻與相關 cue。

空白由目前 cue 開始與之前最晚的結束時間比較，避免巢狀字幕導致誤判。以 99／100／101 ms、首尾相接、巢狀重疊及 CLI 參數驗證規則。

## 檢查字幕單行是否過長

```sh
python -m subtitle_cutcheck examples/line-length.srt --duration 00:00:03,000 --max-line-chars 42 --json
```

這個範例有 41、42 和 43 字元的三行文字，只有第 5 行超限（`line_too_long`，退出 1）。上限預設為 0（不檢查）。逐行計算來源文字的 Unicode code point，包含空格和標記；不計 cue 編號與時碼，不推算播放器寬度或視覺字形數，也不自動換行。

## 檢查同一個 cue 的文字行數

```sh
python -m subtitle_cutcheck examples/cue-lines.srt --duration 00:00:03,000 --max-cue-lines 2 --json
```

第一個 cue 有兩行，通過；第二個有三行，在第一個超限的文字行（第 10 行）回報一次 `too_many_cue_lines`，退出 1。只計來源字幕的文字行，不計 cue 編號、時碼或分隔空行；不推算播放器自動換行。預設 0 不檢查，可和每行字元上限一起使用。

## 檢查每秒字元數

```sh
python -m subtitle_cutcheck examples/reading-speed.srt --duration 00:00:04,000 --max-cps 20 --json
```

三個 cue 都有 20 個字元，分別顯示 1001、1000、999 毫秒。前兩個通過，只有第 3 個 cue 的時碼行（第 11 行）回報 `reading_speed_exceeded`，退出 1。上限採整數比較，恰好達標可通過；`--max-cps 0` 或不指定時不檢查。

字數加總各行來源文字的 Unicode code point，包含空格與標記，不計換行、編號或時碼。這是可自訂的發布門檻，不是播放器的視覺字數或通用的閱讀速度標準；工具不改寫字幕。

### 讀速可略過簡單樣式標記

```sh
python -m subtitle_cutcheck examples/reading-speed-styled.srt --duration 00:00:03,000 --max-cps 7 --cps-ignore-style-tags --json
```

三句都顯示 `Read me`。不加選項時，第 2、3 句因標記也算字元而超限；加上後，顯示 1 秒的兩句通過，只有顯示 750 ms 的第 3 句仍超過 7 字元／秒。選項要求正值 `--max-cps` 或 `--top-cps`，只略過 `<b>`、`<i>`、`<u>` 及相應結束標記（不分 ASCII 大小寫）。有屬性、空白或其他名稱的標記仍算字元；這不是播放器渲染或 HTML 解析。單行上限仍以原始字數判斷，字幕檔不改寫。

### 先找出讀速最高的字幕

```sh
python -m subtitle_cutcheck examples/cps-ranking.srt --duration 00:00:04,000 --top-cps 3 --cps-ignore-style-tags --json
```

`--top-cps N` 列出最多 N 句有文字和有效時段的字幕，不改變通過判定；預設 0 不輸出排行。範例的順序是第 3 句（16 字元／秒）、第 1、2 句（同為 10 字元／秒，按來源行排序）。排行用未四捨五入的讀速比較；報告同時提供時碼行、字數和毫秒數，顯示讀速最多三位小數。

### 讀速達標至少要顯示多久

```sh
python -m subtitle_cutcheck examples/cps-duration-hint.srt --duration 00:00:03,000 --max-cps 6 --cps-ignore-style-tags --json
```

超速項目的 `required_duration_ms` 是達標所需的**總顯示時間**，不是要再加上的毫秒。範例的兩句都是 7 字元：1166 ms 超標，第 1 句的建議至少為 1167 ms；第 2 句剛好顯示 1167 ms，通過。文字報告也會顯示這個數值，不修改時碼。

### 保持開始時間不變，還有空間延長嗎？

```sh
python -m subtitle_cutcheck examples/cps-extension.srt --duration 00:00:02,800 --max-cps 7 --json
```

`available_duration_ms` 是在現有開始時間、下一句與片尾間可用的**總顯示時間**，會扣除設定的 `--min-gap-ms` 或 `--end-margin-ms`。如果已與前句重疊或空白不足，延長片尾無法修復，可用時間回報為 0。只看時碼有效的句子，仍需先處理其他檢查問題。

範例三句都需要 1000 ms；第 1 句恰好有空間（`extension_fits: true`），第 2、3 句分別受下一句、片尾限制，各只有 900 ms。即使有空間，也仍回報當前超速，退出 1。

有可用時間、但延長後仍不夠的句子會額外列出 `max_characters_in_available_time`：用可用時間乘上讀速上限，再向下取整。上述第 2、3 句的 900 ms 各只容納 6 字元（不是 7）。如果保留的時間比目前還短，仍須調整時段；完全沒有可用時段時先處理時碼，不給縮字建議。字元計數沿用已選定的樣式標記規則，不自動改寫。

`extension_limits` 列出決定可用時間的原因：下一句（`next_cue`）、片尾（`video_end`）或設定的片尾保留（`end_margin`）。若前方已重疊（`previous_overlap`）或空白不足（`previous_gap`），優先指出需先修的字幕；涉及其他字幕時會列出該句編號與時碼行號。下一句和片尾同時卡在同一時刻時，兩項都列出，不改變原本檢查結果。

回報字數上限時，`characters_to_remove` 表示在可用的**總顯示時間**內至少要縮掉多少字元。前述範例第 2、3 句各需縮掉 1 個字元。這不是在目前較短的時段直接合格的保證；保留目前時長時，仍須重跑檢查。Unicode 與樣式標記的計法沿用同一次檢查的設定。

若不能改時碼，`characters_to_remove_at_current_duration` 則以**現在的時長**算最少刪字量。範例第 2、3 句保持 500 ms 各要刪 4 字；若延長到 900 ms，各只要刪 1 字。第 1 句也可選擇保持時長、刪 3 字。當現有時長低於 `--min-duration-ms`，或時段本身不符合間隔、重疊或片尾限制時，不會建議保持原時長。

文字提示中的刪字數以 Unicode code point 為單位，不一定等於畫面上的字形數。工具不會正規化或改寫原始字幕。

重現：

    python -m subtitle_cutcheck examples/combining-marks.srt --duration 00:00:02,000 --max-cps 1

兩句外觀相同，但第 2 句的組合重音是獨立 code point，因此只有第 2 句超限。

使用 --json 時，含刪字建議的項目另有 character_count_unit，值為 unicode_code_point；既有數值欄位不變。沒有刪字建議的項目不會新增此欄。

每個 `reading_speed_exceeded` 問題的 JSON 都提供實際計入的字數 `characters`，與 `--top-cps` 採用同一計數方式。

    python -m subtitle_cutcheck examples/combining-marks-styled.srt --duration 00:00:02,000 --max-cps 1 --top-cps 2 --cps-ignore-style-tags --json

略過斜體標籤後，第 1 句計 1 個 code point，第 2 句計 2 個，只有後者超限。移除 `--cps-ignore-style-tags` 再跑一次，標籤也算在內，兩句分別計 8 和 9 個。

## 下一個可驗證的改進
以跨行且帶樣式的字幕驗證：換行符不計入字數，重音和行內空格照常計入。
