from pathlib import Path
from pywinauto import Desktop
import subprocess
import os
import time
import traceback
import ctypes

BASE_DIR = Path(__file__).resolve().parent

PDF_PATH = BASE_DIR / "uploads" / "test.pdf"

REPORTS_DIR = BASE_DIR / "reports"

REPORTS_DIR.mkdir(parents=True, exist_ok=True)

PAC_EXE = Path(os.environ["LOCALAPPDATA"]) / "PAC" / "PAC.exe"

PAC_TITLE = "PAC 2026 - PDF Accessibility Checker"


def get_pac_window():

    desktop = Desktop(backend="uia")

    def find_pac_windows():

        matches = []

        for window in desktop.windows():

            try:

                if (
                    window.window_text() == PAC_TITLE
                    and window.element_info.automation_id == "MainForm"
                    and window.is_visible()
                ):

                    matches.append(window)

            except Exception:

                continue

        return matches

    windows = find_pac_windows()

    if windows:

        print("PAC is already running.")

    else:

        print("Checking for PAC startup...")

        time.sleep(3)

        windows = find_pac_windows()

        if not windows:

            if not PAC_EXE.is_file():

                raise FileNotFoundError(
                    f"PAC executable not found: {PAC_EXE}"
                )

            print("Launching PAC automatically...")

            subprocess.Popen(
                [str(PAC_EXE)],
                cwd=str(PAC_EXE.parent)
            )

            print("PAC launch command executed.")

    print("Waiting for PAC window...")

    deadline = time.monotonic() + 60

    while time.monotonic() < deadline:

        windows = find_pac_windows()

        if len(windows) == 1:

            handle = windows[0].handle

            pac = desktop.window(handle=handle)

            pac.wait(
                "exists visible",
                timeout=10
            )

            print("PAC window detected successfully.")
            print("Window handle:", handle)

            return pac

        if len(windows) > 1:

            print(
                "Multiple PAC windows detected. "
                "Waiting for a unique window..."
            )

        time.sleep(1)

    raise TimeoutError(
        "Could not identify a unique PAC main window."
    )

def get_file_dialog(pac):

    return pac.child_window(
        title_re=r"^Select PDF file.*",
        control_type="Window"
    )


def open_pdf(pdf_path):

    pdf_path = Path(pdf_path).resolve()

    if not pdf_path.is_file():

        raise FileNotFoundError(
            f"PDF not found: {pdf_path}"
        )

    print("=" * 60)
    print("PAC AUTOMATION STARTED")
    print("=" * 60)

    print("Connecting to PAC...")

    pac = get_pac_window()

    print("PAC connected successfully.")
    print("PDF path:", pdf_path)

    file_dialog = get_file_dialog(pac)

    # Check whether the file dialog is already open
    if file_dialog.exists(timeout=2):

        print("File selection dialog already open.")

    else:

        pac.wait("enabled", timeout=20)
        pac.set_focus()

        open_button = pac.child_window(
            auto_id="openButton",
            control_type="Button"
        )

        open_button.wait(
            "visible enabled",
            timeout=20
        )

        open_button.click_input()

        print("Open document button clicked.")

    # Wait for file selection dialog
    file_dialog.wait(
        "exists visible enabled",
        timeout=30
    )

    print("File selection dialog detected.")

    file_dialog.set_focus()

    # Locate filename input
    filename_input = file_dialog.child_window(
        title="File name:",
        auto_id="1148",
        control_type="Edit"
    )

    filename_input.wait(
        "visible enabled",
        timeout=15
    )

    print("Filename input detected.")

    # Enter PDF path
    filename_input.set_edit_text(str(pdf_path))

    print("PDF path entered successfully.")

    # Locate Open button
        # Locate Open button using Windows control ID
    dialog_handle = file_dialog.wrapper_object().handle

    open_dialog_button = file_dialog.child_window(
        auto_id="1",
        control_type="Button"
    )

    try:
        open_dialog_button.wait(
            "visible enabled",
            timeout=5
        )
        open_dialog_button.click_input()
        print("Open button clicked.")

    except Exception as exc:
        if ctypes.windll.user32.IsWindow(dialog_handle):
            print("Using keyboard fallback:", str(exc))
            filename_input.set_focus()
            filename_input.type_keys("{ENTER}")
            print("PDF submitted using Enter key.")
        else:
            print("File dialog already closed.")

    print("PDF submitted to PAC.")

    # Wait for dialog to close
        # Wait for dialog to close using Windows API
    deadline = time.monotonic() + 30

    while time.monotonic() < deadline:

        if not ctypes.windll.user32.IsWindow(dialog_handle):
            break

        if not ctypes.windll.user32.IsWindowVisible(dialog_handle):
            break

        time.sleep(0.5)

    else:

        raise TimeoutError(
            "File selection dialog did not close."
        )

    print("File selection dialog closed.")
    print("Waiting for PDF to load...")

    filename_control = pac.child_window(
        auto_id="filenameLabelValue",
        control_type="Edit"
    )

    deadline = time.monotonic() + 120
    last_error = None

    while time.monotonic() < deadline:

        try:

            loaded_filename = filename_control.get_value()

            if (
                Path(str(loaded_filename)).name.lower()
                == pdf_path.name.lower()
            ):

                print("\n" + "=" * 60)
                print("PDF LOADED SUCCESSFULLY")
                print("=" * 60)

                print("Filename:", loaded_filename)

                return pac

        except Exception as e:

            last_error = str(e)

        time.sleep(1)

    raise TimeoutError(
        f"Could not confirm PDF loading. "
        f"Last error: {last_error}"
    )


def export_pdf_report(pac, pdf_path=PDF_PATH):

    print("\n" + "=" * 60)
    print("PAC REPORT EXPORT STARTED")
    print("=" * 60)

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    timestamp = time.strftime("%Y%m%d_%H%M%S")

    report_path = (
        REPORTS_DIR /
        f"{Path(pdf_path).stem}_PAC_UA_Report_{timestamp}.pdf"
    ).resolve()

    desktop = Desktop(backend="win32")

    process_id = pac.wrapper_object().element_info.process_id

    export_dialog = desktop.window(
        title_re=r"^Export PDF report.*",
        class_name="#32770",
        process=process_id
    )

    # Reuse export dialog if already open
    if export_dialog.exists(timeout=2):

        print("Export dialog already open.")

    else:

        print("Waiting for PDF report button...")

        report_button = pac.child_window(
            auto_id="pdfUaPdfReportButton",
            control_type="Button"
        )

        report_button.wait(
            "exists visible enabled",
            timeout=120
        )

        print("PDF report button detected.")

        pac.set_focus()

        report_button.click_input()

        print("PDF report button clicked.")

    # Wait for native Windows export dialog
    export_dialog.wait(
        "exists visible enabled",
        timeout=30
    )

    print("Export dialog detected successfully.")

    export_dialog.set_focus()

    # Locate filename input
    filename_input = export_dialog.child_window(
        control_id=1001,
        class_name="Edit"
    )

    filename_input.wait(
        "exists visible enabled",
        timeout=15
    )

    print("Report filename input detected.")

    filename_input.set_edit_text(str(report_path))

    if filename_input.window_text() != str(report_path):

        raise RuntimeError(
            "Could not enter the report destination path."
        )

    print("Report path entered:", report_path)

    # Locate Save button
    save_button = export_dialog.child_window(
        control_id=1,
        class_name="Button"
    )

    save_button.wait(
        "exists visible enabled",
        timeout=15
    )

    print("Save button detected.")

    dialog_handle = export_dialog.wrapper_object().handle

    save_button.click_input()

    print("Save button clicked.")
    print("Waiting for report generation...")

    deadline = time.monotonic() + 120

    while time.monotonic() < deadline:

        try:

            dialog_closed = (
                not ctypes.windll.user32.IsWindow(dialog_handle)
                or not ctypes.windll.user32.IsWindowVisible(dialog_handle)
            )

            if dialog_closed and report_path.is_file():

                size = report_path.stat().st_size

                if size > 0:

                    with report_path.open("rb") as file:

                        header = file.read(5)

                        file.seek(max(0, size - 2048))

                        ending = file.read()

                    if header == b"%PDF-" and b"%%EOF" in ending:

                        print("\n" + "=" * 60)
                        print("PAC REPORT GENERATED SUCCESSFULLY")
                        print("=" * 60)

                        print("Report:", report_path)
                        print("File size:", size, "bytes")

                        return report_path

        except OSError:

            pass

        time.sleep(1)

    raise TimeoutError(
        f"PAC report was not generated successfully: {report_path}"
    )

def open_detailed_results(pac):

    print("Opening detailed accessibility results...", flush=True)

    process_id = pac.wrapper_object().element_info.process_id

    desktop = Desktop(backend="win32")

    details_window = desktop.window(
        title_re=r"^Results in Detail.*",
        process=process_id
    )

    if not details_window.exists(timeout=2):

        pac.set_focus()

        buttons = pac.descendants(control_type="Button")

        detail_button = None

        for button in buttons:

            name = button.window_text().strip().lower()

            if "results in detail" in name:
                detail_button = button
                break

        if detail_button is None:
            raise RuntimeError(
                "Detailed results button not found"
            )

        detail_button.wait(
            "visible enabled",
            timeout=120
        ) if hasattr(detail_button, "wait") else None

        detail_button.click_input()

    details_window.wait(
        "exists visible",
        timeout=30
    )

    details_window.set_focus()

    print("Detailed results window opened.", flush=True)

    return details_window
if __name__ == "__main__":

    try:

        pac = open_pdf(PDF_PATH)

        export_pdf_report(pac)

    except Exception as e:

        print("\n" + "=" * 60)
        print("PAC AUTOMATION FAILED")
        print("=" * 60)

        print("Error type:", type(e).__name__)
        print("Error message:", str(e))

        traceback.print_exc()

        raise SystemExit(1)