import sys
import os
import json
import threading
import webbrowser
from datetime import datetime

from PyQt6.QtCore import Qt, pyqtSignal, QObject
from PyQt6.QtWidgets import (
    QApplication,
    QWidget,
    QLabel,
    QPushButton,
    QLineEdit,
    QTextEdit,
    QVBoxLayout,
    QHBoxLayout,
    QFileDialog,
    QProgressBar,
    QComboBox,
    QMessageBox,
    QListWidget,
    QListWidgetItem,
    QFrame,
    QTabWidget,
    QGridLayout,
    QGroupBox,
    QCheckBox,
)

import yt_dlp

APP_NAME = "MediaGrab Pro"
DOWNLOADS_DIR = os.path.join(os.getcwd(), "downloads")
HISTORY_FILE = "history.json"


# =========================
# Utility
# =========================
def ensure_directories():
    os.makedirs(DOWNLOADS_DIR, exist_ok=True)
    if not os.path.exists(HISTORY_FILE):
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump([], f, indent=4)


def format_bytes(size):
    if not size:
        return "Unknown"
    power = 1024
    n = 0
    labels = ["B", "KB", "MB", "GB", "TB"]
    while size > power and n < len(labels) - 1:
        size /= power
        n += 1
    return f"{size:.2f} {labels[n]}"


def format_duration(seconds):
    if not seconds:
        return "Unknown"
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h > 0:
        return f"{h:02}:{m:02}:{s:02}"
    return f"{m:02}:{s:02}"


def save_history(data):
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            history = json.load(f)
    except:
        history = []

    history.insert(0, data)

    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=4, ensure_ascii=False)


def load_history():
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except:
        return []


# =========================
# Signals
# =========================
class WorkerSignals(QObject):
    progress = pyqtSignal(dict)
    info = pyqtSignal(dict)
    finished = pyqtSignal(str)
    error = pyqtSignal(str)
    log = pyqtSignal(str)
    status = pyqtSignal(str)


# =========================
# Downloader Worker
# =========================
class DownloaderWorker:
    def __init__(self, url, save_path, mode, quality, fps, subtitle, signals):
        self.url = url
        self.save_path = save_path
        self.mode = mode
        self.quality = quality
        self.fps = fps
        self.subtitle = subtitle
        self.signals = signals
        self.cancel_requested = False

    def cancel(self):
        self.cancel_requested = True

    def progress_hook(self, d):
        if self.cancel_requested:
            raise Exception("Download dibatalkan oleh user.")

        if d["status"] == "downloading":
            total_bytes = d.get("total_bytes") or d.get("total_bytes_estimate")
            downloaded_bytes = d.get("downloaded_bytes", 0)
            speed = d.get("speed", 0)
            eta = d.get("eta", 0)

            percent = 0
            if total_bytes:
                percent = int(downloaded_bytes / total_bytes * 100)

            self.signals.progress.emit(
                {
                    "percent": percent,
                    "downloaded": format_bytes(downloaded_bytes),
                    "total": format_bytes(total_bytes),
                    "speed": format_bytes(speed) + "/s" if speed else "Unknown",
                    "eta": f"{eta}s" if eta else "Unknown",
                }
            )

        elif d["status"] == "finished":
            self.signals.log.emit("✅ Download selesai, sedang post-processing...")

    def get_format_string(self):
        if self.mode == "Audio (MP3)":
            return "bestaudio/best"

        # Height filter
        quality_height = {
            "Best": None,
            "1080p": 1080,
            "720p": 720,
            "480p": 480,
            "360p": 360,
        }

        # FPS filter
        fps_map = {"Best FPS": None, "60 FPS": 60, "30 FPS": 30, "24 FPS": 24}

        max_height = quality_height.get(self.quality)
        max_fps = fps_map.get(self.fps)

        video_filter = "bestvideo"
        audio_filter = "bestaudio"

        filters = []

        if max_height:
            filters.append(f"height<={max_height}")

        if max_fps:
            filters.append(f"fps<={max_fps}")

        if filters:
            video_filter += "[" + "][".join(filters) + "]"

        return f"{video_filter}+{audio_filter}/best"

    def fetch_info(self):
        try:
            ydl_opts = {"quiet": True, "skip_download": True, "noplaylist": True}

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(self.url, download=False)

            title = info.get("title", "Unknown")
            uploader = info.get("uploader", "Unknown")
            duration = format_duration(info.get("duration"))
            webpage_url = info.get("webpage_url", self.url)

            self.signals.info.emit(
                {
                    "title": title,
                    "uploader": uploader,
                    "duration": duration,
                    "url": webpage_url,
                }
            )

            self.signals.log.emit(f"🎬 Info berhasil diambil: {title}")

        except Exception as e:
            self.signals.error.emit(f"Gagal mengambil info video:\n{str(e)}")

    def run(self):
        try:
            self.signals.status.emit("Mengunduh...")
            self.signals.log.emit(f"🚀 Memulai download: {self.url}")

            output_template = os.path.join(self.save_path, "%(title)s.%(ext)s")

            ydl_opts = {
                "outtmpl": output_template,
                "progress_hooks": [self.progress_hook],
                "noplaylist": True,
                "format": self.get_format_string(),
                "merge_output_format": "mp4",
                "quiet": True,
            }

            # Subtitle
            if self.subtitle:
                ydl_opts["writesubtitles"] = True
                ydl_opts["writeautomaticsub"] = True

            # Audio mode
            if self.mode == "Audio (MP3)":
                ydl_opts["postprocessors"] = [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": "mp3",
                        "preferredquality": "192",
                    }
                ]
            else:
                ydl_opts["postprocessors"] = [
                    {"key": "FFmpegVideoConvertor", "preferedformat": "mp4"}
                ]

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(self.url, download=True)
                filename = ydl.prepare_filename(info)

                if self.mode == "Audio (MP3)":
                    filename = os.path.splitext(filename)[0] + ".mp3"
                else:
                    filename = os.path.splitext(filename)[0] + ".mp4"

                save_history(
                    {
                        "title": info.get("title", "Unknown"),
                        "platform": info.get("extractor_key", "Unknown"),
                        "uploader": info.get("uploader", "Unknown"),
                        "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "path": filename,
                    }
                )

                self.signals.finished.emit(filename)
                self.signals.status.emit("Selesai")
                self.signals.log.emit("🎉 Download berhasil disimpan!")

        except Exception as e:
            self.signals.status.emit("Error")
            self.signals.error.emit(str(e))


# =========================
# Main UI
# =========================
class MediaGrabPro(QWidget):
    def __init__(self):
        super().__init__()
        ensure_directories()

        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(1200, 760)
        self.resize(1280, 800)

        self.worker = None
        self.worker_thread = None
        self.save_path = DOWNLOADS_DIR

        self.init_ui()
        self.apply_styles()
        self.load_history_ui()

    def init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(18, 18, 18, 18)
        main_layout.setSpacing(15)

        # Header
        header = QFrame()
        header.setObjectName("Header")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(20, 20, 20, 20)

        title_box = QVBoxLayout()
        self.title_label = QLabel("🎥 MediaGrab Pro")
        self.title_label.setObjectName("TitleLabel")

        self.subtitle_label = QLabel(
            "Downloader Video Multi-Platform • Praktis • Cepat"
        )
        self.subtitle_label.setObjectName("SubtitleLabel")

        title_box.addWidget(self.title_label)
        title_box.addWidget(self.subtitle_label)

        header_layout.addLayout(title_box)
        header_layout.addStretch()

        self.status_badge = QLabel("Ready")
        self.status_badge.setObjectName("StatusBadge")
        header_layout.addWidget(self.status_badge)

        main_layout.addWidget(header)

        # Tabs
        self.tabs = QTabWidget()
        self.tabs.setObjectName("MainTabs")

        # TAB 1 - Downloader
        self.download_tab = QWidget()
        self.init_download_tab()

        # TAB 2 - History
        self.history_tab = QWidget()
        self.init_history_tab()

        # TAB 3 - About
        self.about_tab = QWidget()
        self.init_about_tab()

        self.tabs.addTab(self.download_tab, "⬇ Downloader")
        self.tabs.addTab(self.history_tab, "🕘 History")
        self.tabs.addTab(self.about_tab, "ℹ About")

        main_layout.addWidget(self.tabs)

    def init_download_tab(self):
        layout = QHBoxLayout(self.download_tab)
        layout.setSpacing(15)

        # Left Panel
        left_panel = QFrame()
        left_panel.setObjectName("Card")
        left_layout = QVBoxLayout(left_panel)
        left_layout.setSpacing(14)

        url_group = QGroupBox("URL Video")
        url_layout = QVBoxLayout(url_group)

        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText(
            "Tempel link video di sini... (TikTok / Instagram / X / YouTube)"
        )
        url_layout.addWidget(self.url_input)

        button_row = QHBoxLayout()
        self.fetch_btn = QPushButton("🔍 Ambil Info")
        self.download_btn = QPushButton("⬇ Download")
        self.cancel_btn = QPushButton("✖ Cancel")
        self.cancel_btn.setEnabled(False)

        button_row.addWidget(self.fetch_btn)
        button_row.addWidget(self.download_btn)
        button_row.addWidget(self.cancel_btn)

        url_layout.addLayout(button_row)
        left_layout.addWidget(url_group)

        options_group = QGroupBox("Pengaturan Download")
        options_layout = QGridLayout(options_group)

        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["Video (MP4)", "Audio (MP3)"])

        self.quality_combo = QComboBox()
        self.quality_combo.addItems(["Best", "1080p", "720p", "480p", "360p"])

        self.fps_combo = QComboBox()
        self.fps_combo.addItems(["Best FPS", "60 FPS", "30 FPS", "24 FPS"])

        self.subtitle_check = QCheckBox("Download subtitle (jika tersedia)")

        self.path_input = QLineEdit(self.save_path)
        self.path_btn = QPushButton("📁 Pilih Folder")

        options_layout.addWidget(QLabel("Mode:"), 0, 0)
        options_layout.addWidget(self.mode_combo, 0, 1)

        options_layout.addWidget(QLabel("Kualitas:"), 1, 0)
        options_layout.addWidget(self.quality_combo, 1, 1)

        options_layout.addWidget(QLabel("FPS:"), 2, 0)
        options_layout.addWidget(self.fps_combo, 2, 1)

        options_layout.addWidget(QLabel("Folder Simpan:"), 3, 0)
        options_layout.addWidget(self.path_input, 3, 1)
        options_layout.addWidget(self.path_btn, 3, 2)

        options_layout.addWidget(self.subtitle_check, 4, 0, 1, 3)

        left_layout.addWidget(options_group)

        progress_group = QGroupBox("Progress Download")
        progress_layout = QVBoxLayout(progress_group)

        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)

        self.progress_info = QLabel("Belum ada proses download.")
        self.progress_info.setWordWrap(True)

        progress_layout.addWidget(self.progress_bar)
        progress_layout.addWidget(self.progress_info)

        left_layout.addWidget(progress_group)

        log_group = QGroupBox("Log Aktivitas")
        log_layout = QVBoxLayout(log_group)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)

        log_layout.addWidget(self.log_box)
        left_layout.addWidget(log_group)

        # Right Panel
        right_panel = QFrame()
        right_panel.setObjectName("Card")
        right_layout = QVBoxLayout(right_panel)
        right_layout.setSpacing(14)

        preview_group = QGroupBox("Preview Informasi Video")
        preview_layout = QVBoxLayout(preview_group)

        self.info_title = QLabel("Judul: -")
        self.info_uploader = QLabel("Uploader: -")
        self.info_duration = QLabel("Durasi: -")
        self.info_url = QLabel("URL: -")
        self.info_url.setWordWrap(True)

        preview_layout.addWidget(self.info_title)
        preview_layout.addWidget(self.info_uploader)
        preview_layout.addWidget(self.info_duration)
        preview_layout.addWidget(self.info_url)

        right_layout.addWidget(preview_group)

        quick_group = QGroupBox("Aksi Cepat")
        quick_layout = QVBoxLayout(quick_group)

        self.open_folder_btn = QPushButton("📂 Buka Folder Download")
        self.clear_log_btn = QPushButton("🧹 Bersihkan Log")
        self.clear_fields_btn = QPushButton("📝 Reset Form")

        quick_layout.addWidget(self.open_folder_btn)
        quick_layout.addWidget(self.clear_log_btn)
        quick_layout.addWidget(self.clear_fields_btn)

        right_layout.addWidget(quick_group)
        right_layout.addStretch()

        layout.addWidget(left_panel, 3)
        layout.addWidget(right_panel, 2)

        # Connect
        self.fetch_btn.clicked.connect(self.fetch_info)
        self.download_btn.clicked.connect(self.start_download)
        self.cancel_btn.clicked.connect(self.cancel_download)
        self.path_btn.clicked.connect(self.select_folder)
        self.open_folder_btn.clicked.connect(self.open_folder)
        self.clear_log_btn.clicked.connect(self.log_box.clear)
        self.clear_fields_btn.clicked.connect(self.reset_form)

    def init_history_tab(self):
        layout = QVBoxLayout(self.history_tab)

        card = QFrame()
        card.setObjectName("Card")
        card_layout = QVBoxLayout(card)

        title = QLabel("Riwayat Download")
        title.setObjectName("SectionTitle")

        self.history_list = QListWidget()

        btn_row = QHBoxLayout()
        self.refresh_history_btn = QPushButton("🔄 Refresh")
        self.open_selected_btn = QPushButton("📂 Buka File / Folder")
        self.clear_history_btn = QPushButton("🗑 Hapus Riwayat")

        btn_row.addWidget(self.refresh_history_btn)
        btn_row.addWidget(self.open_selected_btn)
        btn_row.addWidget(self.clear_history_btn)

        card_layout.addWidget(title)
        card_layout.addWidget(self.history_list)
        card_layout.addLayout(btn_row)

        layout.addWidget(card)

        self.refresh_history_btn.clicked.connect(self.load_history_ui)
        self.open_selected_btn.clicked.connect(self.open_selected_history)
        self.clear_history_btn.clicked.connect(self.clear_history)

    def init_about_tab(self):
        layout = QVBoxLayout(self.about_tab)

        card = QFrame()
        card.setObjectName("Card")
        card_layout = QVBoxLayout(card)

        title = QLabel("Tentang Aplikasi")
        title.setObjectName("SectionTitle")

        desc = QLabel(
            "MediaGrab Pro adalah aplikasi downloader video multi-platform berbasis PyQt6. dan ini masih tahap pengembangan jadi mungkin masih ada yang error/bug jadi maaf yahh :)\n\n"
            "Fitur:\n"
            "• Download Video / Audio\n"
            "• Multi-platform URL downloader\n"
            "• Progress real-time\n"
            "• Riwayat download\n"
            "• UI modern dan profesional\n"
            "• Pilihan kualitas & FPS\n\n"
            "Engine utama: yt-dlp + ffmpeg"
        )
        desc.setWordWrap(True)

        card_layout.addWidget(title)
        card_layout.addWidget(desc)
        card_layout.addStretch()

        layout.addWidget(card)

    def apply_styles(self):
        self.setStyleSheet("""
            QWidget {
                background-color: #0f172a;
                color: #e2e8f0;
                font-family: Segoe UI;
                font-size: 14px;
            }

            #Header {
                background: qlineargradient(
                    x1:0, y1:0, x2:1, y2:0,
                    stop:0 #1e293b,
                    stop:1 #0f172a
                );
                border: 1px solid #334155;
                border-radius: 18px;
            }

            #TitleLabel {
                font-size: 28px;
                font-weight: 700;
                color: #f8fafc;
            }

            #SubtitleLabel {
                font-size: 13px;
                color: #94a3b8;
            }

            #StatusBadge {
                background-color: #22c55e;
                color: white;
                padding: 8px 16px;
                border-radius: 14px;
                font-weight: 600;
            }

            #Card {
                background-color: #111827;
                border: 1px solid #334155;
                border-radius: 20px;
                padding: 10px;
            }

            #SectionTitle {
                font-size: 22px;
                font-weight: 700;
                color: #f8fafc;
            }

            QGroupBox {
                border: 1px solid #334155;
                border-radius: 14px;
                margin-top: 12px;
                padding-top: 14px;
                font-weight: 600;
                background-color: #0b1220;
            }

            QGroupBox::title {
                subcontrol-origin: margin;
                left: 14px;
                padding: 0 6px 0 6px;
                color: #93c5fd;
            }

            QLineEdit, QTextEdit, QComboBox, QListWidget {
                background-color: #1e293b;
                border: 1px solid #475569;
                border-radius: 12px;
                padding: 10px;
                color: #f8fafc;
            }

            QLineEdit:focus, QTextEdit:focus, QComboBox:focus {
                border: 1px solid #3b82f6;
            }

            QPushButton {
                background-color: #2563eb;
                color: white;
                border: none;
                border-radius: 12px;
                padding: 10px 16px;
                font-weight: 600;
            }

            QPushButton:hover {
                background-color: #1d4ed8;
            }

            QPushButton:disabled {
                background-color: #475569;
                color: #cbd5e1;
            }

            QProgressBar {
                background-color: #1e293b;
                border: 1px solid #475569;
                border-radius: 10px;
                text-align: center;
                height: 24px;
            }

            QProgressBar::chunk {
                background-color: #22c55e;
                border-radius: 10px;
            }

            QTabWidget::pane {
                border: 1px solid #334155;
                border-radius: 16px;
                background-color: #0b1220;
            }

            QTabBar::tab {
                background: #1e293b;
                color: #cbd5e1;
                padding: 12px 18px;
                border-top-left-radius: 12px;
                border-top-right-radius: 12px;
                margin-right: 4px;
            }

            QTabBar::tab:selected {
                background: #2563eb;
                color: white;
            }
        """)

    def log(self, message):
        self.log_box.append(f"[{datetime.now().strftime('%H:%M:%S')}] {message}")

    def set_status(self, text, success=True):
        self.status_badge.setText(text)
        color = "#22c55e" if success else "#ef4444"
        self.status_badge.setStyleSheet(f"""
            background-color: {color};
            color: white;
            padding: 8px 16px;
            border-radius: 14px;
            font-weight: 600;
        """)

    def select_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Pilih Folder Simpan", self.save_path
        )
        if folder:
            self.save_path = folder
            self.path_input.setText(folder)

    def fetch_info(self):
        url = self.url_input.text().strip()
        if not url:
            QMessageBox.warning(self, "Peringatan", "Masukkan URL terlebih dahulu.")
            return

        self.signals = WorkerSignals()
        self.worker = DownloaderWorker(
            url=url,
            save_path=self.path_input.text().strip(),
            mode=self.mode_combo.currentText(),
            quality=self.quality_combo.currentText(),
            fps=self.fps_combo.currentText(),
            subtitle=self.subtitle_check.isChecked(),
            signals=self.signals,
        )

        self.signals.info.connect(self.update_info_ui)
        self.signals.error.connect(self.show_error)
        self.signals.log.connect(self.log)

        threading.Thread(target=self.worker.fetch_info, daemon=True).start()

    def start_download(self):
        url = self.url_input.text().strip()
        if not url:
            QMessageBox.warning(self, "Peringatan", "Masukkan URL terlebih dahulu.")
            return

        save_path = self.path_input.text().strip()
        if not os.path.exists(save_path):
            os.makedirs(save_path, exist_ok=True)

        self.signals = WorkerSignals()
        self.worker = DownloaderWorker(
            url=url,
            save_path=save_path,
            mode=self.mode_combo.currentText(),
            quality=self.quality_combo.currentText(),
            fps=self.fps_combo.currentText(),
            subtitle=self.subtitle_check.isChecked(),
            signals=self.signals,
        )

        self.signals.progress.connect(self.update_progress)
        self.signals.finished.connect(self.download_finished)
        self.signals.error.connect(self.show_error)
        self.signals.log.connect(self.log)
        self.signals.status.connect(self.handle_status)

        self.download_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress_bar.setValue(0)
        self.progress_info.setText("Memulai download...")

        self.worker_thread = threading.Thread(target=self.worker.run, daemon=True)
        self.worker_thread.start()

    def cancel_download(self):
        if self.worker:
            self.worker.cancel()
            self.log("⛔ Permintaan cancel dikirim...")
            self.set_status("Membatalkan...", False)

    def update_progress(self, data):
        self.progress_bar.setValue(data["percent"])
        self.progress_info.setText(
            f"Progress: {data['percent']}%\n"
            f"Downloaded: {data['downloaded']} / {data['total']}\n"
            f"Speed: {data['speed']} | ETA: {data['eta']}"
        )

    def update_info_ui(self, info):
        self.info_title.setText(f"Judul: {info['title']}")
        self.info_uploader.setText(f"Uploader: {info['uploader']}")
        self.info_duration.setText(f"Durasi: {info['duration']}")
        self.info_url.setText(f"URL: {info['url']}")

    def download_finished(self, filepath):
        self.download_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.progress_bar.setValue(100)
        self.progress_info.setText(f"Download selesai!\nFile: {filepath}")
        self.set_status("Selesai", True)
        self.load_history_ui()

        QMessageBox.information(self, "Berhasil", f"Download selesai!\n\n{filepath}")

    def handle_status(self, status):
        if status == "Mengunduh...":
            self.set_status("Downloading...", True)
        elif status == "Selesai":
            self.set_status("Done", True)
        elif status == "Error":
            self.set_status("Error", False)

    def show_error(self, error_message):
        self.download_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.set_status("Error", False)
        self.log(f"❌ ERROR: {error_message}")
        QMessageBox.critical(self, "Error", error_message)

    def open_folder(self):
        folder = self.path_input.text().strip()
        if os.path.exists(folder):
            webbrowser.open(folder)
        else:
            QMessageBox.warning(self, "Folder Tidak Ada", "Folder belum tersedia.")

    def reset_form(self):
        self.url_input.clear()
        self.progress_bar.setValue(0)
        self.progress_info.setText("Belum ada proses download.")
        self.info_title.setText("Judul: -")
        self.info_uploader.setText("Uploader: -")
        self.info_duration.setText("Durasi: -")
        self.info_url.setText("URL: -")
        self.mode_combo.setCurrentIndex(0)
        self.quality_combo.setCurrentIndex(0)
        self.fps_combo.setCurrentIndex(0)
        self.subtitle_check.setChecked(False)
        self.set_status("Ready", True)

    def load_history_ui(self):
        self.history_list.clear()
        history = load_history()

        for item in history:
            text = (
                f"🎬 {item.get('title', '-')}\n"
                f"📺 Platform: {item.get('platform', '-')}\n"
                f"👤 Uploader: {item.get('uploader', '-')}\n"
                f"🕒 {item.get('date', '-')}\n"
                f"📁 {item.get('path', '-')}"
            )
            list_item = QListWidgetItem(text)
            list_item.setData(Qt.ItemDataRole.UserRole, item.get("path", ""))
            self.history_list.addItem(list_item)

    def open_selected_history(self):
        item = self.history_list.currentItem()
        if not item:
            QMessageBox.warning(self, "Peringatan", "Pilih riwayat terlebih dahulu.")
            return

        path = item.data(Qt.ItemDataRole.UserRole)
        if path and os.path.exists(path):
            webbrowser.open(path)
        else:
            folder = os.path.dirname(path)
            if os.path.exists(folder):
                webbrowser.open(folder)
            else:
                QMessageBox.warning(
                    self, "Tidak Ditemukan", "File/folder tidak ditemukan."
                )

    def clear_history(self):
        reply = QMessageBox.question(
            self,
            "Konfirmasi",
            "Yakin ingin menghapus semua riwayat?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )

        if reply == QMessageBox.StandardButton.Yes:
            with open(HISTORY_FILE, "w", encoding="utf-8") as f:
                json.dump([], f)
            self.load_history_ui()
            self.log("🗑 Riwayat berhasil dihapus.")


# =========================
# Main
# =========================
if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    window = MediaGrabPro()
    window.show()

    sys.exit(app.exec())
