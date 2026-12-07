"""Liga tudo: ferramentas, motor de voz e interface."""
import sys

from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication

from . import confirm
from .bus import bus
from .tools import load_all


def run() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Jarvis")
    app.setQuitOnLastWindowClosed(False)

    from .ui import theme
    from .ui.main_window import MainWindow
    from .ui.ilha import Ilha
    from .ui.mini import MiniAvatar
    from .voice.live import LiveEngine

    from . import runtime, settings
    theme.set_accent(settings.get("accent"))
    app.setStyleSheet(theme.build_qss())
    load_all()

    engine = LiveEngine()
    runtime.engine = engine
    win = MainWindow(engine)
    win.mini = MiniAvatar(engine, win)
    win.ilha = Ilha(engine, win)

    confirm.set_handler(bus.confirm_request.emit)
    bus.quit_requested.connect(app.quit)
    QShortcut(QKeySequence(QKeySequence.StandardKey.Quit), win, activated=app.quit)
    app.aboutToQuit.connect(engine.stop)

    from . import gestures
    app.aboutToQuit.connect(gestures.stop)

    from . import telegram
    app.aboutToQuit.connect(telegram.stop)

    from . import web
    app.aboutToQuit.connect(web.stop)

    from . import diag, hotkey
    try:   # ⌘1 (ou ⌃⌥ Espaço, se outro app já usa): recortar a tela e o Jarvis resolve
        from plugins import resolver
        combo = next((c for c in (resolver.HOTKEY, "ctrl+alt+space") if hotkey.register(c, resolver.from_hotkey)), None)
        diag.event("atalho resolver", combo or "não registrado")
    except Exception as e:
        diag.error("atalho resolver", e)
    app.aboutToQuit.connect(hotkey.unregister_all)

    win.show()
    engine.start()
    gestures.start()
    telegram.apply_settings()
    web.apply_settings()
    return app.exec()
