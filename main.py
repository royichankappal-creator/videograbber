import os
import re
import threading
import sqlite3
import urllib.parse
from datetime import datetime

import requests
from kivy.app import App
from kivy.clock import Clock
from kivy.lang import Builder
from kivy.properties import StringProperty, NumericProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.popup import Popup
from kivy.uix.label import Label

KV = r"""
<DownloaderRoot>:
    orientation: "vertical"
    padding: "14dp"
    spacing: "10dp"
    canvas.before:
        Color:
            rgba: (0.055, 0.075, 0.12, 1)
        Rectangle:
            pos: self.pos
            size: self.size
    Label:
        text: "VIDEODROP"
        size_hint_y: None
        height: "42dp"
        bold: True
        font_size: "23sp"
        color: (0.35, 0.78, 1, 1)
    Label:
        text: "Download media you are authorised to save"
        size_hint_y: None
        height: "24dp"
        font_size: "12sp"
        color: (0.72, 0.78, 0.86, 1)
    TextInput:
        id: url_input
        hint_text: "Paste a direct HTTPS/HTTP media URL"
        multiline: False
        size_hint_y: None
        height: "48dp"
        padding: ["12dp", "12dp"]
    Spinner:
        id: format_spinner
        text: "Keep original file (MP4 / MP3 / other)"
        values: ["Keep original file (MP4 / MP3 / other)", "MP4 direct link", "MP3 direct link"]
        size_hint_y: None
        height: "46dp"
    Button:
        text: "ADD TO DOWNLOAD QUEUE"
        size_hint_y: None
        height: "48dp"
        background_normal: ""
        background_color: (0.08, 0.43, 0.72, 1)
        on_release: root.add_one()
    TextInput:
        id: batch_input
        hint_text: "Batch mode: paste one direct media URL per line"
        multiline: True
        size_hint_y: None
        height: "95dp"
        padding: ["10dp", "10dp"]
    Button:
        text: "DOWNLOAD BATCH"
        size_hint_y: None
        height: "44dp"
        background_normal: ""
        background_color: (0.13, 0.32, 0.48, 1)
        on_release: root.add_batch()
    Label:
        id: status
        text: root.status_text
        size_hint_y: None
        height: "32dp"
        color: (0.9, 0.93, 1, 1)
        halign: "left"
        text_size: self.size
    ProgressBar:
        max: 100
        value: root.progress
        size_hint_y: None
        height: "12dp"
    Label:
        text: "DOWNLOAD HISTORY"
        size_hint_y: None
        height: "28dp"
        bold: True
        color: (0.35, 0.78, 1, 1)
    ScrollView:
        do_scroll_x: False
        GridLayout:
            id: history_list
            cols: 1
            spacing: "6dp"
            size_hint_y: None
            height: self.minimum_height
    Button:
        text: "REFRESH HISTORY"
        size_hint_y: None
        height: "42dp"
        background_normal: ""
        background_color: (0.20, 0.24, 0.32, 1)
        on_release: root.refresh_history()
"""

def safe_filename(name):
    name = urllib.parse.unquote(name or "download")
    name = re.sub(r'[\\/:*?"<>|]+', "_", name).strip(" .")
    return (name[:120] or "download")

class DownloaderRoot(BoxLayout):
    status_text = StringProperty("Ready")
    progress = NumericProperty(0)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.queue = []
        self.busy = False
        Clock.schedule_once(lambda dt: self.refresh_history(), 0.2)

    def app(self):
        return App.get_running_app()

    def add_one(self):
        url = self.ids.url_input.text.strip()
        if not self.valid_url(url):
            self.message("Enter a valid direct HTTP or HTTPS media URL.")
            return
        self.queue.append(url)
        self.ids.url_input.text = ""
        self.start_next()

    def add_batch(self):
        urls = [x.strip() for x in self.ids.batch_input.text.splitlines() if x.strip()]
        valid = [u for u in urls if self.valid_url(u)]
        if not valid:
            self.message("No valid HTTP/HTTPS URLs found in the batch.")
            return
        self.queue.extend(valid)
        self.ids.batch_input.text = ""
        self.message(f"Added {len(valid)} URL(s) to the queue.")
        self.start_next()

    def valid_url(self, url):
        try:
            p = urllib.parse.urlparse(url)
            return p.scheme in ("http", "https") and bool(p.netloc)
        except Exception:
            return False

    def start_next(self):
        if self.busy or not self.queue:
            if not self.busy:
                self.set_status("Queue finished. Ready for another download.")
            return
        self.busy = True
        url = self.queue.pop(0)
        threading.Thread(target=self.download, args=(url,), daemon=True).start()

    def download(self, url):
        try:
            response = requests.get(url, stream=True, timeout=(20, 60),
                                    headers={"User-Agent": "VideoDrop/1.0"})
            response.raise_for_status()
            disposition = response.headers.get("content-disposition", "")
            match = re.search(r'filename="?([^";]+)', disposition, re.I)
            if match:
                filename = safe_filename(match.group(1))
            else:
                filename = safe_filename(os.path.basename(urllib.parse.urlparse(url).path))
            if "." not in filename:
                ctype = response.headers.get("content-type", "").lower()
                ext = ".mp4" if "video" in ctype else ".mp3" if "audio" in ctype else ".bin"
                filename += ext
            dest_dir = self.app().download_dir
            os.makedirs(dest_dir, exist_ok=True)
            base, ext = os.path.splitext(filename)
            dest = os.path.join(dest_dir, filename)
            n = 1
            while os.path.exists(dest):
                dest = os.path.join(dest_dir, f"{base}_{n}{ext}")
                n += 1
            total = int(response.headers.get("content-length", 0) or 0)
            done = 0
            with open(dest, "wb") as f:
                for chunk in response.iter_content(chunk_size=256 * 1024):
                    if chunk:
                        f.write(chunk)
                        done += len(chunk)
                        pct = min(100, done * 100 / total) if total else 0
                        Clock.schedule_once(lambda dt, p=pct, d=done, t=total:
                                            self.update_progress(p, d, t), 0)
            self.app().save_history(filename, dest, "Completed")
            Clock.schedule_once(lambda dt: self.finish_ok(filename, dest), 0)
        except Exception as e:
            Clock.schedule_once(lambda dt, err=str(e): self.finish_error(err), 0)

    def update_progress(self, pct, done, total):
        self.progress = pct
        if total:
            self.status_text = f"Downloading… {pct:.1f}% ({done // 1024} / {total // 1024} KB)"
        else:
            self.status_text = f"Downloading… {done // 1024} KB"

    def finish_ok(self, filename, path):
        self.progress = 100
        self.status_text = f"Saved: {filename}"
        self.busy = False
        self.refresh_history()
        self.start_next()

    def finish_error(self, error):
        self.progress = 0
        self.status_text = "Download failed: " + error[:140]
        self.busy = False
        self.start_next()

    def set_status(self, value):
        self.status_text = value

    def message(self, value):
        Popup(title="VideoDrop", content=Label(text=value),
              size_hint=(0.85, 0.28)).open()

    def refresh_history(self):
        box = self.ids.history_list
        box.clear_widgets()
        rows = self.app().get_history()
        if not rows:
            box.add_widget(Label(text="No downloads yet", size_hint_y=None, height="36dp",
                                color=(0.7, 0.75, 0.82, 1)))
        for filename, path, status, created in rows:
            label = Label(text=f"{filename}\\n{status} • {created}",
                          size_hint_y=None, height="54dp", halign="left",
                          valign="middle", color=(0.9, 0.93, 1, 1))
            label.bind(size=lambda inst, val: setattr(inst, "text_size", val))
            box.add_widget(label)

class VideoDropApp(App):
    def build(self):
        self.title = "VideoDrop"
        self.download_dir = os.path.join(self.user_data_dir, "Downloads")
        os.makedirs(self.download_dir, exist_ok=True)
        self.db_path = os.path.join(self.user_data_dir, "history.db")
        self.init_db()
        Builder.load_string(KV)
        return DownloaderRoot()

    def init_db(self):
        with sqlite3.connect(self.db_path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS downloads
                          (id INTEGER PRIMARY KEY AUTOINCREMENT,
                           filename TEXT, path TEXT, status TEXT, created TEXT)""")

    def save_history(self, filename, path, status):
        with sqlite3.connect(self.db_path) as db:
            db.execute("INSERT INTO downloads(filename,path,status,created) VALUES(?,?,?,?)",
                       (filename, path, status, datetime.now().strftime("%Y-%m-%d %H:%M")))

    def get_history(self):
        with sqlite3.connect(self.db_path) as db:
            return db.execute("SELECT filename,path,status,created FROM downloads ORDER BY id DESC LIMIT 50").fetchall()

if __name__ == "__main__":
    VideoDropApp().run()