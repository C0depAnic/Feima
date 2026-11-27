#!/usr/bin/env python3
"""cyber_light 0.1 — DDC/CI brightness indicator for the KDE system tray."""
import argparse
from pathlib import Path
import re
import shutil
import sys

from PyQt6.QtCore import QLockFile, QProcess, QStandardPaths, Qt, QTimer
from PyQt6.QtGui import QColor, QCursor, QFont, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon


def parse_brightness(output):
    match = re.search(r"^VCP\s+10\s+C\s+(\d+)\s+(\d+)\s*$", output, re.MULTILINE)
    if not match:
        raise ValueError("The monitor did not return a readable brightness value.")
    current, maximum = map(int, match.groups())
    if maximum <= 0 or not 0 <= current <= maximum:
        raise ValueError("The monitor returned an invalid brightness value.")
    return current, maximum


def make_icon(percent=None):
    pix = QPixmap(128, 128)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#19212b"))
    painter.setPen(QPen(QColor("#e7ba54"), 4))
    painter.drawRoundedRect(4, 4, 120, 120, 24, 24)
    label = "?" if percent is None else str(percent)
    painter.setPen(QColor("#ffe094"))
    painter.setFont(QFont("DejaVu Sans", 44 if len(label) < 3 else 36, QFont.Weight.Bold))
    painter.drawText(6, 5, 116, 103, Qt.AlignmentFlag.AlignCenter, label)
    painter.setPen(QPen(QColor("#44505c"), 7))
    painter.drawLine(24, 107, 104, 107)
    if percent is not None and percent > 0:
        painter.setPen(QPen(QColor("#e7ba54"), 7))
        painter.drawLine(24, 107, 24 + round(80 * percent / 100), 107)
    painter.end()
    return QIcon(pix)


def desktop_quote(value):
    # Desktop Entry Exec quoting; literal percent must escape field-code parsing.
    value = str(value).replace("%", "%%")
    for char in ("\\", '"', "`", "$"):
        value = value.replace(char, "\\" + char)
    return '"' + value + '"'


class BrightnessTray(QSystemTrayIcon):
    def __init__(self, app, args, executable):
        super().__init__(make_icon(), app)
        self.args = args
        self.executable = executable
        self.current = None
        self.maximum = None
        self.pending_delta = 0
        self.active = False
        self.operation = None
        self.timed_out = False
        self.autostart_path = Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.ConfigLocation)) / "autostart/cyber-svetlina.desktop"
        self.menu = QMenu()
        self.status = self.menu.addAction("Reading brightness…")
        self.status.setEnabled(False)
        self.menu.addSeparator()
        self.menu.addAction(f"Brighter  +{args.step}", lambda: self.change(args.step))
        self.menu.addAction(f"Dimmer  −{args.step}", lambda: self.change(-args.step))
        self.menu.addAction("Read now", self.refresh)
        self.menu.addSeparator()
        self.autostart = self.menu.addAction("Start at login")
        self.autostart.setCheckable(True)
        self.autostart.setChecked(self.autostart_path.exists())
        self.autostart.triggered.connect(self.set_autostart)
        self.menu.addSeparator()
        self.menu.addAction("Quit indicator", app.quit)
        self.setContextMenu(self.menu)
        self.activated.connect(self.on_activate)
        self.setToolTip("cyber_light — reading monitor")
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        # Inherit the session environment, fixing only the CLI output language.
        from PyQt6.QtCore import QProcessEnvironment
        env = QProcessEnvironment.systemEnvironment()
        env.insert("LC_ALL", "C")
        self.process.setProcessEnvironment(env)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.process_error)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.kill_timeout)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(round(args.interval * 1000))
        self.show()
        QTimer.singleShot(0, self.refresh)
        app.aboutToQuit.connect(self.shutdown)

    def on_activate(self, reason):
        if reason in (self.ActivationReason.Trigger, self.ActivationReason.DoubleClick):
            self.menu.popup(QCursor.pos())

    def refresh(self):
        if not self.active:
            self.start("read")

    def change(self, delta):
        self.pending_delta += delta
        if not self.active:
            self.run_pending()

    def run_pending(self):
        if self.pending_delta:
            delta = self.pending_delta
            self.pending_delta = 0
            self.start("write", delta)
        else:
            self.start("read")

    def start(self, operation, delta=0):
        self.active = True
        self.operation = operation
        self.timed_out = False
        command = ["--display", str(self.args.display)]
        if operation == "read":
            command += ["getvcp", "10", "--terse"]
        else:
            command += ["setvcp", "10", "+" if delta > 0 else "-", str(abs(delta))]
        self.process.start(self.executable, command)
        self.timeout.start(8000)

    def kill_timeout(self):
        self.timed_out = True
        self.process.kill()

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.timeout.stop()
            self.active = False
            self.pending_delta = 0
            self.show_error("Cannot start ddcutil: " + self.process.errorString())

    def finished(self, code, status):
        self.timeout.stop()
        operation = self.operation
        output = bytes(self.process.readAllStandardOutput()).decode("utf-8", "replace")
        errors = bytes(self.process.readAllStandardError()).decode("utf-8", "replace")
        self.active = False
        if self.timed_out or code != 0 or status != QProcess.ExitStatus.NormalExit:
            self.pending_delta = 0
            self.show_error("Monitor did not respond (8-second timeout)." if self.timed_out else
                            (errors.strip() or output.strip() or "DDC/CI command failed."))
            return
        if operation == "read":
            try:
                self.current, self.maximum = parse_brightness(output)
            except ValueError as exc:
                self.show_error(str(exc))
                return
            percent = round(100 * self.current / self.maximum)
            self.setIcon(make_icon(percent))
            self.status.setText(f"Brightness: {percent}%  ({self.current}/{self.maximum})")
            self.setToolTip(f"cyber_light — {percent}%\nMonitor {self.args.display}\n"
                            "Click: menu • polling every " + str(self.args.interval) + " s")
            if self.pending_delta:
                self.run_pending()
        else:
            # Always read the actual monitor value; never display an assumed value.
            self.run_pending()

    def show_error(self, message):
        self.setIcon(make_icon())
        self.status.setText("Brightness: unavailable")
        self.setToolTip("cyber_light — " + message[:600] + "\nRetrying automatically.")
        print(message, file=sys.stderr, flush=True)

    def set_autostart(self, enabled):
        try:
            if enabled:
                self.autostart_path.parent.mkdir(parents=True, exist_ok=True)
                command = " ".join(desktop_quote(part) for part in (
                    sys.executable, Path(__file__).resolve(), "--display", self.args.display,
                    "--interval", self.args.interval, "--step", self.args.step))
                text = ("[Desktop Entry]\nType=Application\nName=cyber_light\n"
                        "Comment=DDC/CI monitor brightness indicator\n"
                        f"Exec={command}\nTerminal=false\nIcon=display-brightness\n")
                temp = self.autostart_path.with_suffix(".tmp")
                temp.write_text(text, encoding="utf-8")
                temp.replace(self.autostart_path)
            else:
                self.autostart_path.unlink(missing_ok=True)
        except OSError as exc:
            self.autostart.setChecked(self.autostart_path.exists())
            QMessageBox.warning(None, "cyber_light", "Could not save autostart settings:\n" + str(exc))

    def shutdown(self):
        self.timer.stop()
        self.timeout.stop()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
        self.hide()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--display", type=int, default=1)
    parser.add_argument("--interval", type=float, default=3.0, help="Polling interval in seconds")
    parser.add_argument("--step", type=int, default=5)
    args = parser.parse_args()
    if args.display < 1 or args.interval < 1 or args.step < 1:
        parser.error("Display and step must be positive; interval must be at least 1 second.")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("cyber_light")
    app.setDesktopFileName("cyber-svetlina")
    app.setQuitOnLastWindowClosed(False)
    runtime = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.RuntimeLocation)
    lock = QLockFile(str(Path(runtime) / "cyber-svetlina.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        print("cyber_light is already running — look for the number in the system tray.")
        return 0
    executable = shutil.which("ddcutil")
    if not executable:
        QMessageBox.critical(None, "cyber_light", "ddcutil is missing. Install: sudo apt install ddcutil")
        return 1
    tray = BrightnessTray(app, args, executable)
    result = app.exec()
    lock.unlock()
    return result


if __name__ == "__main__":
    sys.exit(main())
