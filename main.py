# -*- coding: utf-8 -*-
"""
店家素材自動收集器
------------------
1. 掃 Gmail 未處理、含附件的店家來信
2. 下載圖片／菜單等附件
3. 在 Google Drive 指定路徑下，以「寄件者顯示名稱」建立店家資料夾
4. 把附件全部丟進去，並把信件標上「已處理」標籤避免重複

用法:
    python main.py --auth      首次授權（會開瀏覽器，只需做一次）
    python main.py             正式執行（排程呼叫這個）
    python main.py --dry-run   只列出會做什麼，不下載也不上傳
"""

import argparse
import base64
import io
import json
import logging
import os
import re
import sys
import time
from datetime import datetime
from email.header import decode_header, make_header
from email.utils import parseaddr

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseUpload

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
CREDENTIALS_PATH = os.path.join(BASE_DIR, "credentials.json")
TOKEN_PATH = os.path.join(BASE_DIR, "token.json")
LOG_DIR = os.path.join(BASE_DIR, "logs")

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/drive",
]

FOLDER_MIME = "application/vnd.google-apps.folder"

DEFAULT_CONFIG = {
    "gmail_query": "has:attachment newer_than:60d",
    "sender_whitelist": [],
    "processed_label": "素材已處理",
    "drive_parent_folder_id": "",
    "allowed_extensions": [
        ".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif",
        ".bmp", ".tif", ".tiff", ".pdf", ".ai", ".psd", ".zip", ".rar",
    ],
    "min_attachment_bytes": 20480,
    "skip_inline_images": True,
    "max_messages_per_run": 50,
    "store_name_overrides": {},
}


# --------------------------------------------------------------------------
# 基礎設定
# --------------------------------------------------------------------------
def setup_logging():
    os.makedirs(LOG_DIR, exist_ok=True)
    log_file = os.path.join(LOG_DIR, datetime.now().strftime("%Y-%m") + ".log")
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(fmt)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(file_handler)

    # pythonw.exe（排程無視窗）沒有 stdout，加 console handler 會噴錯
    if sys.stdout is not None:
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(fmt)
        root.addHandler(console)


def load_config():
    if not os.path.exists(CONFIG_PATH):
        raise SystemExit(
            f"找不到設定檔 {CONFIG_PATH}\n"
            "請先把 config.example.json 複製成 config.json 並填入 drive_parent_folder_id。"
        )
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        user_cfg = json.load(f)

    cfg = dict(DEFAULT_CONFIG)
    cfg.update(user_cfg)

    if not cfg["drive_parent_folder_id"]:
        raise SystemExit("config.json 的 drive_parent_folder_id 還沒填（Drive 上層資料夾 ID）。")

    cfg["allowed_extensions"] = [e.lower() for e in cfg["allowed_extensions"]]
    return cfg


# --------------------------------------------------------------------------
# 授權
# --------------------------------------------------------------------------
def get_credentials(interactive=False):
    creds = None
    if os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            save_token(creds)
            return creds
        except Exception as exc:
            logging.warning("Token 更新失敗，需要重新授權：%s", exc)
            creds = None

    if not interactive:
        raise SystemExit(
            "尚未授權或授權已失效。請在這台電腦上執行一次：\n"
            "    python main.py --auth"
        )

    if not os.path.exists(CREDENTIALS_PATH):
        raise SystemExit(
            f"找不到 {CREDENTIALS_PATH}\n"
            "請到 Google Cloud Console 建立 OAuth 用戶端 ID（類型選「桌面應用程式」），\n"
            "下載 JSON 後改名為 credentials.json 放在本資料夾。"
        )

    flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_PATH, SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    save_token(creds)
    return creds


def save_token(creds):
    with open(TOKEN_PATH, "w", encoding="utf-8") as f:
        f.write(creds.to_json())


def api_call(request, retries=4):
    """對 Google API 呼叫做指數退避重試（429 / 5xx）。"""
    delay = 2
    for attempt in range(retries):
        try:
            return request.execute()
        except HttpError as exc:
            status = getattr(exc.resp, "status", 0)
            if status in (429, 500, 502, 503, 504) and attempt < retries - 1:
                logging.warning("API %s，%s 秒後重試（第 %s 次）", status, delay, attempt + 1)
                time.sleep(delay)
                delay *= 2
                continue
            raise


# --------------------------------------------------------------------------
# Gmail
# --------------------------------------------------------------------------
def decode_mime(value):
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def get_header(message, name):
    for h in message.get("payload", {}).get("headers", []):
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


ILLEGAL_CHARS = re.compile(r'[\/:*?"<>|\r\n\t]')
# 寄件者顯示名稱常見雜訊，建資料夾前先清掉
NOISE_PATTERNS = [
    re.compile(r"^\s*(re|fw|fwd)\s*[:：]\s*", re.I),
    re.compile(r"\s*\(.*?@.*?\)\s*"),
]


def sanitize_folder_name(name):
    name = ILLEGAL_CHARS.sub(" ", name)
    for pat in NOISE_PATTERNS:
        name = pat.sub(" ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:100]


def extract_store_name(from_header, overrides):
    """店家名稱 = 寄件者顯示名稱；沒有顯示名稱就退而用信箱 @ 前面那段。"""
    display, addr = parseaddr(from_header)
    display = sanitize_folder_name(decode_mime(display))
    addr = (addr or "").strip().lower()

    # 手動對照表優先（同一店家換信箱、或顯示名稱是人名時用）
    if addr and addr in overrides:
        return sanitize_folder_name(overrides[addr]), addr

    if display:
        return display, addr

    if addr:
        return sanitize_folder_name(addr.split("@")[0]), addr

    return "未知店家", ""


def build_query(cfg, label_name):
    parts = [cfg["gmail_query"].strip()]
    if label_name:
        parts.append(f'-label:"{label_name}"')
    whitelist = [s.strip() for s in cfg.get("sender_whitelist", []) if s.strip()]
    if whitelist:
        parts.append("from:({})".format(" OR ".join(whitelist)))
    return " ".join(p for p in parts if p)


def ensure_label(gmail, label_name):
    labels = api_call(gmail.users().labels().list(userId="me")).get("labels", [])
    for lb in labels:
        if lb["name"] == label_name:
            return lb["id"]
    created = api_call(
        gmail.users().labels().create(
            userId="me",
            body={
                "name": label_name,
                "labelListVisibility": "labelShow",
                "messageListVisibility": "show",
            },
        )
    )
    logging.info("已建立 Gmail 標籤：%s", label_name)
    return created["id"]


def list_messages(gmail, query, limit):
    messages, page_token = [], None
    while len(messages) < limit:
        resp = api_call(
            gmail.users().messages().list(
                userId="me",
                q=query,
                maxResults=min(100, limit - len(messages)),
                pageToken=page_token,
            )
        )
        messages.extend(resp.get("messages", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return messages[:limit]


def iter_attachments(payload, cfg):
    """遞迴走訪 MIME 結構，挑出真正的附件（過濾簽名檔內嵌小圖）。"""
    parts = payload.get("parts")
    if parts:
        for part in parts:
            yield from iter_attachments(part, cfg)
        return

    filename = decode_mime(payload.get("filename", ""))
    body = payload.get("body", {})
    attachment_id = body.get("attachmentId")
    if not filename or not attachment_id:
        return

    headers = {h.get("name", "").lower(): h.get("value", "") for h in payload.get("headers", [])}
    if cfg["skip_inline_images"]:
        disposition = headers.get("content-disposition", "").lower()
        if "inline" in disposition or headers.get("content-id"):
            return

    ext = os.path.splitext(filename)[1].lower()
    if cfg["allowed_extensions"] and ext not in cfg["allowed_extensions"]:
        return

    size = body.get("size", 0)
    if size and size < cfg["min_attachment_bytes"]:
        return

    yield {
        "filename": filename,
        "attachment_id": attachment_id,
        "size": size,
        "mime_type": payload.get("mimeType", "application/octet-stream"),
    }


def download_attachment(gmail, message_id, attachment_id):
    att = api_call(
        gmail.users().messages().attachments().get(
            userId="me", messageId=message_id, id=attachment_id
        )
    )
    return base64.urlsafe_b64decode(att["data"].encode("utf-8"))


# --------------------------------------------------------------------------
# Google Drive
# --------------------------------------------------------------------------
def escape_query_value(value):
    return value.replace("\\", "\\\\").replace("'", "\\'")


def find_or_create_folder(drive, name, parent_id, cache):
    if name in cache:
        return cache[name]

    query = (
        f"name = '{escape_query_value(name)}' and mimeType = '{FOLDER_MIME}' "
        f"and '{parent_id}' in parents and trashed = false"
    )
    resp = api_call(
        drive.files().list(
            q=query,
            fields="files(id, name)",
            pageSize=10,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        )
    )
    files = resp.get("files", [])
    if files:
        folder_id = files[0]["id"]
    else:
        created = api_call(
            drive.files().create(
                body={"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]},
                fields="id",
                supportsAllDrives=True,
            )
        )
        folder_id = created["id"]
        logging.info("  + 新建店家資料夾：%s", name)

    cache[name] = folder_id
    return folder_id


def list_existing_filenames(drive, folder_id):
    names, page_token = set(), None
    while True:
        resp = api_call(
            drive.files().list(
                q=f"'{folder_id}' in parents and trashed = false",
                fields="nextPageToken, files(name)",
                pageSize=1000,
                pageToken=page_token,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
        )
        names.update(f["name"] for f in resp.get("files", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            return names


def unique_filename(filename, taken):
    if filename not in taken:
        return filename
    stem, ext = os.path.splitext(filename)
    n = 2
    while f"{stem}_{n}{ext}" in taken:
        n += 1
    return f"{stem}_{n}{ext}"


def upload_file(drive, folder_id, filename, data, mime_type):
    media = MediaIoBaseUpload(io.BytesIO(data), mimetype=mime_type, resumable=len(data) > 5 * 1024 * 1024)
    return api_call(
        drive.files().create(
            body={"name": filename, "parents": [folder_id]},
            media_body=media,
            fields="id, name",
            supportsAllDrives=True,
        )
    )


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------
def run(cfg, dry_run=False):
    creds = get_credentials(interactive=False)
    gmail = build("gmail", "v1", credentials=creds, cache_discovery=False)
    drive = build("drive", "v3", credentials=creds, cache_discovery=False)

    parent_id = cfg["drive_parent_folder_id"]
    parent = api_call(
        drive.files().get(fileId=parent_id, fields="id, name", supportsAllDrives=True)
    )
    logging.info("Drive 目標路徑：%s (%s)", parent["name"], parent_id)

    label_name = cfg["processed_label"]
    label_id = None if dry_run else ensure_label(gmail, label_name)

    query = build_query(cfg, label_name)
    logging.info("Gmail 搜尋條件：%s", query)

    messages = list_messages(gmail, query, cfg["max_messages_per_run"])
    if not messages:
        logging.info("沒有待處理的新信件，結束。")
        return

    logging.info("找到 %s 封待處理信件%s", len(messages), "（--dry-run 不會實際下載）" if dry_run else "")

    folder_cache, filename_cache = {}, {}
    total_uploaded = total_skipped = failed_messages = 0

    for idx, ref in enumerate(messages, 1):
        try:
            message = api_call(
                gmail.users().messages().get(userId="me", id=ref["id"], format="full")
            )
            subject = decode_mime(get_header(message, "Subject")) or "(無主旨)"
            store_name, sender_addr = extract_store_name(
                get_header(message, "From"), cfg.get("store_name_overrides", {})
            )

            attachments = list(iter_attachments(message.get("payload", {}), cfg))
            logging.info(
                "[%s/%s] %s ← %s（%s 個附件）", idx, len(messages), subject, store_name, len(attachments)
            )

            if not attachments:
                # 沒有可收的附件也標記已處理，下次不用再撈
                if not dry_run:
                    api_call(
                        gmail.users().messages().modify(
                            userId="me", id=ref["id"], body={"addLabelIds": [label_id]}
                        )
                    )
                continue

            if dry_run:
                for att in attachments:
                    logging.info("    → %s / %s (%s KB)", store_name, att["filename"], att["size"] // 1024)
                continue

            folder_id = find_or_create_folder(drive, store_name, parent_id, folder_cache)
            if folder_id not in filename_cache:
                filename_cache[folder_id] = list_existing_filenames(drive, folder_id)
            taken = filename_cache[folder_id]

            for att in attachments:
                if att["filename"] in taken:
                    logging.info("    = 已存在，跳過：%s", att["filename"])
                    total_skipped += 1
                    continue
                data = download_attachment(gmail, ref["id"], att["attachment_id"])
                name = unique_filename(att["filename"], taken)
                upload_file(drive, folder_id, name, data, att["mime_type"])
                taken.add(name)
                total_uploaded += 1
                logging.info("    ✓ 已上傳：%s (%s KB)", name, len(data) // 1024)

            api_call(
                gmail.users().messages().modify(
                    userId="me", id=ref["id"], body={"addLabelIds": [label_id]}
                )
            )

        except Exception:
            failed_messages += 1
            logging.exception("處理信件 %s 時發生錯誤，略過這封繼續", ref["id"])

    logging.info(
        "完成：上傳 %s 個檔案、跳過 %s 個重複、%s 封信處理失敗",
        total_uploaded, total_skipped, failed_messages,
    )


def main():
    parser = argparse.ArgumentParser(description="店家素材自動收集器")
    parser.add_argument("--auth", action="store_true", help="首次授權（會開瀏覽器）")
    parser.add_argument("--dry-run", action="store_true", help="只列出會做什麼，不下載也不上傳")
    args = parser.parse_args()

    setup_logging()

    if args.auth:
        get_credentials(interactive=True)
        logging.info("授權完成，token.json 已產生。之後排程就能無人值守執行。")
        return

    logging.info("=" * 60)
    try:
        run(load_config(), dry_run=args.dry_run)
    except SystemExit as exc:
        logging.error("%s", exc)
        raise
    except Exception:
        logging.exception("執行失敗")
        sys.exit(1)


if __name__ == "__main__":
    main()
