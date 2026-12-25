# -*- coding: utf-8 -*-
"""離線測試純邏輯（不需要 Google 授權）：店名解析、附件過濾、搜尋條件組合。"""
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import main

CFG = dict(main.DEFAULT_CONFIG)
ok = fail = 0

def check(label, got, want):
    global ok, fail
    if got == want:
        ok += 1
        print(f"  PASS  {label} -> {got!r}")
    else:
        fail += 1
        print(f"  FAIL  {label} -> got {got!r}, want {want!r}")

print("\n[1] 店家名稱解析")
cases = [
    ('"喜財快餐便當店" <xicai@example.com>', "喜財快餐便當店"),
    ("喜財快餐便當店 <xicai@example.com>", "喜財快餐便當店"),
    ("<noname@example.com.tw>", "noname"),
    ("plain@example.com", "plain"),
    ('"阿明/小吃店" <a@b.com>', "阿明 小吃店"),          # 斜線是 Drive 非法字元
    ('"老王牛肉麵 (wang@x.com)" <wang@x.com>', "老王牛肉麵"),  # 去掉括號信箱雜訊
    ('=?UTF-8?B?5Zac6LKh5b+r6aSQ?= <b64@x.com>', "喜財快餐"),  # RFC2047 編碼
    ("", "未知店家"),
]
for header, want in cases:
    name, _ = main.extract_store_name(header, {})
    check(header[:40] or "(空)", name, want)

print("\n[2] 對照表覆寫（店家用個人 Gmail 寄件）")
name, addr = main.extract_store_name("小美 <meimei@example.com>", {"meimei@example.com": "喜財快餐便當店"})
check("overrides", (name, addr), ("喜財快餐便當店", "meimei@example.com"))

print("\n[3] Gmail 搜尋條件")
c = dict(CFG); c["sender_whitelist"] = ["a@x.com", "b@y.com"]
check("含白名單", main.build_query(c, "素材已處理"),
      'has:attachment newer_than:60d -label:"素材已處理" from:(a@x.com OR b@y.com)')
check("無白名單", main.build_query(CFG, "素材已處理"),
      'has:attachment newer_than:60d -label:"素材已處理"')

print("\n[4] 附件過濾（巢狀 MIME）")
payload = {"parts": [
    {"mimeType": "text/html", "filename": "", "body": {"size": 900}},
    {"mimeType": "multipart/related", "parts": [
        {"mimeType": "image/jpeg", "filename": "招牌炒飯.jpg",
         "body": {"size": 850000, "attachmentId": "A1"}, "headers": []},
        {"mimeType": "image/png", "filename": "簽名檔.png",   # 內嵌簽名圖，要濾掉
         "body": {"size": 4000, "attachmentId": "A2"},
         "headers": [{"name": "Content-ID", "value": "<sig>"}]},
    ]},
    {"mimeType": "application/pdf", "filename": "最新菜單.pdf",
     "body": {"size": 300000, "attachmentId": "A3"}, "headers": []},
    {"mimeType": "application/octet-stream", "filename": "報價.docx",  # 副檔名不在白名單
     "body": {"size": 300000, "attachmentId": "A4"}, "headers": []},
    {"mimeType": "image/jpeg", "filename": "tiny.jpg",       # 太小，當作裝飾圖
     "body": {"size": 1200, "attachmentId": "A5"}, "headers": []},
]}
got = [a["filename"] for a in main.iter_attachments(payload, CFG)]
check("挑出的附件", got, ["招牌炒飯.jpg", "最新菜單.pdf"])

print("\n[5] 檔名去重 / Drive query 逸出")
taken = {"a.jpg", "a_2.jpg"}
check("重複檔名", main.unique_filename("a.jpg", taken), "a_3.jpg")
check("新檔名", main.unique_filename("b.jpg", taken), "b.jpg")
check("單引號逸出", main.escape_query_value("Joe's 咖啡"), "Joe\\'s 咖啡")
check("反斜線逸出", main.escape_query_value("A\\B"), "A\\\\B")

print(f"\n結果：{ok} 通過、{fail} 失敗")
sys.exit(1 if fail else 0)
