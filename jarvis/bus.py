"""Canal de eventos entre o motor de voz (outra thread) e a interface (Qt).

Sinais emitidos de qualquer thread chegam na thread da interface com segurança.
"""
from PyQt6.QtCore import QObject, pyqtSignal


class Bus(QObject):
    state = pyqtSignal(str)              # conectando / online / offline / sem_chave
    muted_changed = pyqtSignal(bool)
    user_partial = pyqtSignal(str)       # transcrição ao vivo do que você fala
    user_text = pyqtSignal(str)
    assistant_partial = pyqtSignal(str)
    assistant_text = pyqtSignal(str)
    tool_event = pyqtSignal(str, object)  # nome da ferramenta, argumentos
    log = pyqtSignal(str)
    confirm_request = pyqtSignal(object)
    memory_changed = pyqtSignal()
    board = pyqtSignal(object)            # cartão para o quadro
    quit_requested = pyqtSignal()
    gestures_changed = pyqtSignal(bool)
    diag = pyqtSignal()                   # novo evento no diagnóstico
    wake_changed = pyqtSignal(bool)       # True = acordado (modo palavra de ativação)


bus = Bus()
