# -*- coding: utf-8 -*-
"""用假的 Gmail / Drive API 跑完整流程，驗證建資料夾、上傳、標記已處理、跳過重複。"""
import base64, json, sys, io, logging
from unittest import mock
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import main

# ---- 假信件 -------------------------------------------------------------
def att_part(name, size, aid, mime="image/jpeg", headers=None):
    return {"mimeType": mime, "filename": name,
            "body": {"size": size, "attachmentId": aid}, "headers": headers or []}

MESSAGES = {
    "m1": {"id": "m1", "payload": {
        "headers": [{"name": "From", "value": '"喜財快餐便當店" <xicai@example.com>'},
                    {"name": "Subject", "value": "餐點照片提供"}],
        "parts": [att_part("招牌排骨飯.jpg", 900000, "a1"),
                  att_part("封面照.jpg", 800000, "a2"),
                  att_part("logo.png", 5000, "a3", "image/png",
                           [{"name": "Content-ID", "value": "<inline>"}])]}},
    "m2": {"id": "m2", "payload": {
        "headers": [{"name": "From", "value": '"喜財快餐便當店" <xicai@example.com>'},
                    {"name": "Subject", "value": "補寄菜單"}],
        "parts": [att_part("最新菜單.pdf", 400000, "a4", "application/pdf"),
                  att_part("招牌排骨飯.jpg", 900000, "a5")]}},  # 與 m1 同名 → 應跳過
    "m3": {"id": "m3", "payload": {
        "headers": [{"name": "From", "value": "老王牛肉麵 <wang@example.com>"},
                    {"name": "Subject", "value": "注意事項（純文字）"}],
        "parts": [{"mimeType": "text/plain", "filename": "", "body": {"size": 120}}]}},
}

class Req:
    def __init__(self, value): self.value = value
    def execute(self): return self.value

class FakeGmail:
    def __init__(self, log): self.log = log
    def users(self): return self
    def labels(self): return self
    def messages(self): return self
    def attachments(self): return self
    def list(self, **kw):
        if "q" in kw:
            return Req({"messages": [{"id": k} for k in MESSAGES]})
        return Req({"labels": []})
    def create(self, **kw):
        self.log.append(("create_label", kw["body"]["name"]))
        return Req({"id": "LBL"})
    def get(self, **kw):
        if "messageId" in kw:
            return Req({"data": base64.urlsafe_b64encode(b"x" * 1000).decode()})
        return Req(MESSAGES[kw["id"]])
    def modify(self, **kw):
        self.log.append(("label", kw["id"], kw["body"]["addLabelIds"]))
        return Req({})

class FakeDrive:
    def __init__(self, log):
        self.log, self.folders, self.files_in = log, {}, {}
        self._n = 0
    def files(self): return self
    def get(self, **kw): return Req({"id": kw["fileId"], "name": "店家素材"})
    def list(self, **kw):
        q = kw["q"]
        if "mimeType" in q:                       # 找店家資料夾
            name = q.split("name = '")[1].split("'")[0]
            fid = self.folders.get(name)
            return Req({"files": [{"id": fid, "name": name}] if fid else []})
        fid = q.split("'")[1]                     # 列資料夾內既有檔案
        return Req({"files": [{"name": n} for n in self.files_in.get(fid, [])]})
    def create(self, **kw):
        body = kw["body"]
        if body.get("mimeType") == main.FOLDER_MIME:
            self._n += 1
            fid = f"F{self._n}"
            self.folders[body["name"]] = fid
            self.files_in[fid] = []
            self.log.append(("folder", body["name"]))
            return Req({"id": fid})
        parent = body["parents"][0]
        self.files_in.setdefault(parent, []).append(body["name"])
        self.log.append(("upload", parent, body["name"]))
        return Req({"id": "X", "name": body["name"]})

# ---- 執行 ---------------------------------------------------------------
log = []
gmail, drive = FakeGmail(log), FakeDrive(log)
cfg = dict(main.DEFAULT_CONFIG)
cfg["drive_parent_folder_id"] = "ROOT"

logging.getLogger().addHandler(logging.NullHandler())
with mock.patch.object(main, "get_credentials", return_value=None), \
     mock.patch.object(main, "build", side_effect=lambda n, v, **k: gmail if n == "gmail" else drive), \
     mock.patch.object(main, "MediaIoBaseUpload", lambda *a, **k: None):
    main.run(cfg, dry_run=False)

print("\n--- 實際發生的動作 ---")
for entry in log:
    print(" ", entry)

expect = [
    ("create_label", "素材已處理"),
    ("folder", "喜財快餐便當店"),
    ("upload", "F1", "招牌排骨飯.jpg"),
    ("upload", "F1", "封面照.jpg"),
    ("label", "m1", ["LBL"]),
    ("upload", "F1", "最新菜單.pdf"),
    ("label", "m2", ["LBL"]),
    ("label", "m3", ["LBL"]),
]
print("\n檢查：")
for e in expect:
    print(("  PASS  " if e in log else "  FAIL  ") + str(e))
no_inline = not any(a[0] == "upload" and a[2] == "logo.png" for a in log)
print(("  PASS  " if no_inline else "  FAIL  ") + "內嵌簽名圖 logo.png 未被上傳")
dup = [a for a in log if a[0] == "upload" and a[2] == "招牌排骨飯.jpg"]
print(("  PASS  " if len(dup) == 1 else "  FAIL  ") + f"重複檔名只上傳一次（實際 {len(dup)} 次）")
one_folder = len([a for a in log if a[0] == "folder"]) == 1
print(("  PASS  " if one_folder else "  FAIL  ") + "同店家兩封信共用一個資料夾")
bad = [e for e in expect if e not in log]
sys.exit(1 if (bad or not no_inline or len(dup) != 1 or not one_folder) else 0)
