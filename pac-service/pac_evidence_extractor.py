import time
import re
import base64
import ctypes
import hashlib
from io import BytesIO
from pywinauto import Desktop
from PIL import ImageGrab, ImageChops, ImageOps
import pytesseract

pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


def extract_page_number(image, cache=None):
    try:
        width, height = image.size
        region = image.crop((int(width * 0.05), int(height * 0.50),
                             int(width * 0.50), int(height * 0.95)))
        key = (region.size, hashlib.sha256(region.tobytes()).digest())
        if cache is not None and key in cache:
            page = cache[key]
            print("Page number extracted (cache):", page, flush=True)
            return page
        region = ImageOps.autocontrast(ImageOps.grayscale(region))
        region = region.resize((region.width * 3, region.height * 3))
        text = pytesseract.image_to_string(region, lang="eng", config="--psm 11", timeout=3)
        pages = {int(value) for value in re.findall(r"(?im)^\s*Page\s+([1-9]\d*)\s*$", text)}
        if len(pages) == 1:
            page = pages.pop()
            if cache is not None:
                cache[key] = page
            print("Page number extracted:", page, flush=True)
            return page
               # Search the observed page caption area.
        # Only accept an explicitly recognized page number.
        if not pages:
            focused = image.crop((
                int(width * 0.18),
                int(height * 0.635),
                int(width * 0.32),
                int(height * 0.675)
            ))

            focused = ImageOps.autocontrast(
                ImageOps.grayscale(focused)
            )

            focused = focused.resize((
                focused.width * 6,
                focused.height * 6
            ))

            focused = ImageOps.expand(
                focused, border=30, fill=255
            )

            fallback = pytesseract.image_to_string(
                focused,
                lang="eng",
                config="--psm 7",
                timeout=3
            )

            match = re.fullmatch(
                r"Page\s+([1-9]\d*)",
                fallback.strip(),
                re.I
            )

            if match:
                page = int(match.group(1))

                if cache is not None:
                    cache[key] = page

                print(
                    "Page number extracted (fallback):",
                    page,
                    flush=True
                )

                return page
        print("Page number not confirmed by OCR", flush=True)
    except Exception as exc:
        print("Page OCR unavailable:", repr(exc), flush=True)
    return None


class EvidenceReader:
    def __init__(self, native, window):
        self.native = native
        self.window = window
        self.page_cache = {}

    def capture(self, expected_finding=None):
        def skip(reason):
            print("Evidence skipped:", reason, flush=True)
            return None
        time.sleep(0.6)
        screen = ctypes.windll.user32
        def foreground_ok():
            hwnd = screen.GetForegroundWindow()
            return hwnd == self.native.handle or screen.GetAncestor(hwnd, 2) == self.native.handle
        if not foreground_ok():
            self.native.set_focus()
            time.sleep(0.3)
        if not foreground_ok():
            return skip("Results window is not foreground")
        try:
            label = self.window.child_window(auto_id="errorLabel", control_type="Text")
            if not label.exists(timeout=0.5):
                return skip("errorLabel unavailable")
            finding = label.window_text().strip()
            if not finding or (expected_finding and finding != expected_finding.strip()):
                return skip(f"Label mismatch: expected {expected_finding!r}, got {finding!r}")
            panel = self.window.child_window(auto_id="displayPanel", control_type="Pane").wrapper_object()
            rect = panel.rectangle()
        except Exception as exc:
            return skip(repr(exc))
        page = None
        try:
            for item in panel.descendants(control_type="Text"):
                match = re.fullmatch(r"Page\s+(\d+)", item.window_text().strip(), re.I)
                if match:
                    page = int(match.group(1))
                    break
        except Exception as exc:
            print("Page label lookup:", repr(exc), flush=True)
        if rect.right <= rect.left or rect.bottom <= rect.top:
            return skip("Invalid panel rectangle")
        left, top = screen.GetSystemMetrics(76), screen.GetSystemMetrics(77)
        right = left + screen.GetSystemMetrics(78)
        bottom = top + screen.GetSystemMetrics(79)
        if not (left <= rect.left < rect.right <= right and top <= rect.top < rect.bottom <= bottom):
            return skip(f"Panel outside virtual desktop: {rect}")
        image = ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom), all_screens=True).convert("RGB")
        if not foreground_ok():
            return skip("Foreground changed during capture")
        background = image.copy()
        background.paste(image.getpixel((0, 0)), (0, 0, image.width, image.height))
        if ImageChops.difference(image, background).getbbox() is None:
            return skip("Blank evidence panel")
        if page is None:
            page = extract_page_number(image, self.page_cache)
        image.thumbnail((1000, 800))
        buffer = BytesIO()
        image.save(buffer, format="JPEG", quality=78, optimize=True)
        return {"finding": finding, "pageNumber": page, "evidenceAvailable": True,
                "evidenceImage": "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii"),
                "imageWidth": image.width, "imageHeight": image.height}


def extract_selected_evidence(expected_finding=None):
    native = Desktop(backend="win32").window(title_re=r"^Results in Detail.*")
    native.wait("exists visible", timeout=10)
    native = native.wrapper_object()
    native.set_focus()
    window = Desktop(backend="uia").window(handle=native.handle)
    return EvidenceReader(native, window).capture(expected_finding)
