import ctypes


def _show_error(message: str) -> None:
    ctypes.windll.user32.MessageBoxW(None, message, "MSI Forge", 0x10)


def main() -> None:
    try:
        from source.app import MsiForgeApp

        MsiForgeApp().launch()
    except Exception as error:
        if isinstance(error, ModuleNotFoundError) and error.name == "webview":
            _show_error(
                "pywebview is not installed.\n\n"
                "Run:\npy -m pip install -r requirements.txt"
            )
        else:
            _show_error(
                f"The application could not start.\n\n"
                f"{type(error).__name__}: {error}"
            )


if __name__ == "__main__":
    main()
