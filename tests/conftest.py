import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_PLATFORMTHEME", "")


def pytest_unconfigure(config):
    """PySide se cae al destruir la aplicación de las pruebas de ventana.

    Las pruebas ya informaron su resultado. Salir aquí evita ese cierre.
    """
    if getattr(config, "_hyperx_qt_used", False):
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(int(getattr(config, "_hyperx_exit", 0)))


def pytest_sessionfinish(session, exitstatus):
    try:
        from PySide6.QtWidgets import QApplication
    except Exception:
        return
    if QApplication.instance() is not None:
        session.config._hyperx_qt_used = True
        session.config._hyperx_exit = int(exitstatus)
