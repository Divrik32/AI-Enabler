import json
import ctypes
import time
import re

from pywinauto import Desktop, mouse
from pywinauto.keyboard import send_keys
from pac_evidence_extractor import EvidenceReader
from PIL import ImageGrab


def extract_detailed_results():

    started = time.monotonic()
    native = Desktop(backend="win32").window(
        title_re="^Results in Detail.*"
    )

    native.wait("exists", timeout=10)
    native = native.wrapper_object()

    native.maximize()
    native.set_focus()

    time.sleep(1.5)

    print("Detailed results window focused.", flush=True)

    window = Desktop(backend="uia").window(
        handle=native.handle
    )

    tree = window.child_window(
        auto_id="issueTreeList",
        control_type="Tree"
    ).wrapper_object()

    viewport_wrappers = {}
    read_metrics = {"calls": 0, "seconds": 0.0}

    def read_rows_once(light=False):
        read_started = time.monotonic()
        viewport_wrappers.clear()
        result = []
        bounds = tree.rectangle()
        shot = None if light else ImageGrab.grab(bbox=(bounds.left, bounds.top, bounds.right, bounds.bottom)).convert("RGB")

        for row in tree.descendants(
            control_type="TreeItem"
        ):
            try:
                cells = row.children(
                    control_type="DataItem"
                )

                if not cells:
                    continue

                rect = cells[0].rectangle()
                values = []

                for cell in cells[:1 if light else 4]:
                    try:
                        value = cell.iface_value.CurrentValue
                    except Exception:
                        value = cell.window_text()

                    values.append(str(value or ""))

                while len(values) < 4:
                    values.append("-")

                match = re.search(
                    r"row\s+(\d+)",
                    cells[0].window_text()
                )

                if not match:
                    continue

                if light:
                    viewport_wrappers[int(match.group(1))] = (row, cells[0])
                    result.append({"index": int(match.group(1)),
                                   "checkpoint": values[0], "x": rect.left,
                                   "y": (rect.top + rect.bottom) // 2})
                    continue

                # Status glyph is immediately before the checkpoint text.
                # Use color only as a candidate hint, not as a finding count.
                y = (rect.top + rect.bottom) // 2 - bounds.top
                x = rect.left - bounds.left
                crop = shot.crop((max(0,x-28), max(0,y-8), min(shot.width,x+8), min(shot.height,y+8)))
                colored = sum(1 for r,g,b in crop.getdata() if r > 125 and r > g*1.35 and r > b*1.45)
                result.append({
                    "statusHint": colored >= 8,
                    "cellCount": len(cells),
                    "index": int(match.group(1)),
                    "hasCountCells": any(
                        value.strip().replace(",", "").isdigit()
                        for value in values[1:4]
                    ),
                    "checkpoint": values[0],
                    "passed": values[1],
                    "warnings": values[2],
                    "failed": values[3],
                    "x": rect.left,
                    "y": (rect.top + rect.bottom) // 2
                })

            except Exception:
                continue

        read_metrics["calls"] += 1
        read_metrics["seconds"] += time.monotonic() - read_started
        return sorted(
            result,
            key=lambda item: item["index"]
        )

    def read_rows(light=False):
        nonlocal tree
        last_error = None
        for attempt in range(4):
            try:
                if attempt:
                    print("Viewport recovery attempt:", attempt, "/ 3", flush=True)
                    native.set_focus()
                    time.sleep(0.35 * attempt)
                    tree = window.child_window(
                        auto_id="issueTreeList", control_type="Tree"
                    ).wrapper_object()
                rows = read_rows_once(light=light)
                if rows:
                    return rows
                last_error = RuntimeError("Empty viewport")
            except Exception as exc:
                last_error = exc
            viewport_wrappers.clear()
        raise RuntimeError("Viewport unavailable after recovery attempts") from last_error

    def row_matches(record, selected=False):
        try:
            item, cell = viewport_wrappers[record["index"]]
            if selected and not item.iface_selection_item.CurrentIsSelected:
                return False
            match = re.search(r"row\s+(\d+)", cell.window_text())
            rect = cell.rectangle()
            return bool(match and int(match.group(1)) == record["index"]
                        and rect.left == record["x"]
                        and (rect.top + rect.bottom) // 2 == record["y"]
                        and str(cell.iface_value.CurrentValue or "") == record["checkpoint"])
        except Exception:
            return False

    def signature(rows):
        return [
            (r["index"], r["checkpoint"], r["x"])
            for r in rows
        ]

    def full_expand_root(name):

        native.set_focus()
        time.sleep(0.3)

        rect = tree.rectangle()

        scroll_point = (
            rect.left + 150,
            rect.top + 100
        )

        mouse.scroll(
            coords=scroll_point,
            wheel_dist=100
        )

        time.sleep(0.5)

        for navigation_attempt in range(150):

            for row in tree.descendants(control_type="TreeItem"):

                cells = row.children(control_type="DataItem")

                if not cells:
                    continue

                try:
                    value = cells[0].iface_value.CurrentValue
                except Exception:
                    value = cells[0].window_text()

                if str(value).strip() != name:
                    continue

                cell_rect = cells[0].rectangle()

                if not (
                    rect.top + 25
                    < (cell_rect.top + cell_rect.bottom) // 2
                    < rect.bottom - 15
                ):
                    continue

                print("Root located:", name, flush=True)

                cells[0].click_input(button="right")
                time.sleep(0.4)

                for menu_attempt in range(5):

                    visible_items = {}

                    for popup in Desktop(backend="uia").windows():

                        try:
                            if popup.element_info.process_id != native.process_id():
                                continue

                            for item in popup.descendants(control_type="MenuItem"):

                                if not item.is_visible():
                                    continue

                                if not item.is_enabled():
                                    continue

                                label = item.window_text().strip()

                                if label in ("Full Expand", "Full Collapse"):
                                    visible_items[label] = item

                        except Exception:
                            continue

                    if "Full Expand" in visible_items:

                        visible_items["Full Expand"].click_input()

                        time.sleep(0.5)

                        print(
                            "Full Expand completed:",
                            name,
                            flush=True
                        )

                        return

                    if "Full Collapse" in visible_items:

                        visible_items["Full Collapse"].click_input()

                        time.sleep(0.4)

                        mouse.scroll(
                            coords=scroll_point,
                            wheel_dist=100
                        )

                        time.sleep(0.3)

                        break

                    time.sleep(0.2)

                else:
                    raise RuntimeError(
                        "Visible expansion menu unavailable: " + name
                    )

                break

            else:

                mouse.scroll(
                    coords=scroll_point,
                    wheel_dist=-2
                )

                time.sleep(0.2)

        raise RuntimeError(
            "Root navigation limit reached: " + name
        )


    print("Starting native bulk expansion...", flush=True)

    for root_name in ("Quality", "WCAG", "PDF/UA"):
        full_expand_root(root_name)

    print("Native bulk expansion completed.", flush=True)

    rect = tree.rectangle()

    mouse.scroll(
        coords=(rect.left + 150, rect.top + 100),
        wheel_dist=1000
    )

    time.sleep(0.4)

    initial = read_rows()

    if not initial:
        raise RuntimeError("No checkpoint rows found")


    tree_rect = tree.rectangle()

    mouse.click(coords=(
        initial[0]["x"] + 10,
        initial[0]["y"]
    ))

    send_keys("^{HOME}")
    time.sleep(0.5)

    initial = read_rows()
    if not initial or initial[0]["index"] != 0:
        raise RuntimeError("Tree reset did not reach row zero")
    base_x = initial[0]["x"]
    collected = {}
    evidence_by_index = {}
    evidence_bytes = 0
    max_evidence_bytes = 6 * 1024 * 1024
    attempted = set()
    expanded = 3
    unchanged = 0

    scroll_point = (tree_rect.left + 100, tree_rect.bottom - 50)
    def viewports():
        rows = read_rows()
        step = 5
        stalled = 0
        for _ in range(1500):
            if not rows:
                raise RuntimeError("Tree viewport unavailable")
            yield rows
            for _ in range(step):
                mouse.scroll(coords=scroll_point, wheel_dist=-1)
                time.sleep(0.04)
            time.sleep(0.25)
            after = read_rows()
            if not after:
                raise RuntimeError("Tree viewport disappeared")
            if signature(after) == signature(rows):
                stalled += 1
                if stalled >= 2:
                    return
            else:
                stalled = 0
                # Recover overlap if the scroll moved too far.
                while min(r["index"] for r in after) > max(r["index"] for r in rows) + 1:
                    mouse.scroll(coords=scroll_point, wheel_dist=1)
                    time.sleep(0.2)
                    previous = signature(after)
                    after = read_rows()
                    if not after or signature(after) == previous:
                        raise RuntimeError("Could not recover skipped rows")
                    step = max(1, step-1)
            rows = after
        raise RuntimeError("Tree navigation limit reached")

    for rows in viewports():
        for row in rows:
            collected[row["index"]] = row
        print("Reading expanded tree:", len(collected), "rows collected", flush=True)
    if sorted(collected) != list(range(len(collected))):
        raise RuntimeError("Tree row indices are incomplete")

    def count(value):
        value = str(value or "").strip().replace(",", "")

        if value.isdigit():
            return int(value)

        return 0

    roots = []
    stack = []

    ordered = sorted(
        collected.values(),
        key=lambda item: item["index"]
    )

    for row in ordered:

        depth = max(
            0,
            round((row["x"] - base_x) / 24)
        )

        node = {
            "id": str(row["index"]),
            "name": row["checkpoint"],
            "passed": count(row["passed"]),
            "warnings": count(row["warnings"]),
            "failed": count(row["failed"]),
            "depth": depth,
            "children": [],
            "isFinding": False,
            "visualEvidence": evidence_by_index.get(row["index"])
        }

        while stack and stack[-1]["depth"] >= depth:
            stack.pop()

        if stack:
            stack[-1]["children"].append(node)
        else:
            roots.append(node)

        stack.append(node)

    # Phase 2: Identify individual findings after tree extraction

    print("Tree extraction completed:", len(ordered), flush=True)
    print("Tree phase seconds:", round(time.monotonic() - started, 2), flush=True)

    targets = {}
    rows_by_index = {
        row["index"]: row for row in ordered
    }

    def identify_findings(nodes, parent=None):
        for node in nodes:

            row = rows_by_index[int(node["id"])]

            is_finding = (
                not node["children"]
                and not row["hasCountCells"]
                and (row["statusHint"] or row["cellCount"] == 1 or (parent is not None and len(parent["children"]) == parent["failed"] + parent["warnings"] and all(not c["children"] and not rows_by_index[int(c["id"])]["hasCountCells"] for c in parent["children"])))
                and parent is not None
                and (
                    parent["failed"] > 0
                    or parent["warnings"] > 0
                )
            )

            node["isFinding"] = is_finding

            if is_finding:
                targets[int(node["id"])] = node

            identify_findings(node["children"], node)

    identify_findings(roots)

    print("Evidence candidates:", len(targets), flush=True)

    print("Tree viewport read metrics:", read_metrics, flush=True)
    read_metrics = {"calls": 0, "seconds": 0.0}
    reused_viewports = 0
    evidence_attempted = set()
    evidence_started = time.monotonic()
    evidence_deadline = evidence_started + 300
    reader = EvidenceReader(native, window)
    evidence_error = None
    if targets:
        try:
            native.set_focus()
            # Use the same keyboard reset that worked in phase 1.
            visible = read_rows(light=True)
            if visible:
                row = next(r for r in visible if tree_rect.top + 30 < r["y"] < tree_rect.bottom - 20)
                mouse.click(coords=(min(row["x"]+10, tree_rect.right-30), row["y"]))
                send_keys("^{HOME}")
                time.sleep(0.5)
            rows = read_rows(light=True)
            print("Evidence start indices:", [r["index"] for r in rows], flush=True)
            if not rows or min(r["index"] for r in rows) != 0:
                raise RuntimeError("Evidence reset did not reach row zero")
            stalled = 0
            evidence_step = 5
            scroll_batches = 0
            for _ in range(1500):
                if time.monotonic() >= evidence_deadline:
                    print("Evidence time budget reached", flush=True)
                    break
                if len(evidence_attempted) >= len(targets):
                    break
                eligible = [r for r in rows if r["index"] in targets
                            and r["index"] not in evidence_attempted
                            and r["checkpoint"] == targets[r["index"]]["name"]
                            and r["x"] == rows_by_index[r["index"]]["x"]
                            and tree_rect.top+30 < r["y"] < tree_rect.bottom-20]
                if eligible:
                    row = eligible[0]
                    index = row["index"]
                    # Cached positions must still identify the intended row.
                    if not row_matches(row):
                        rows = read_rows(light=True)
                        refreshed = next((r for r in rows if r["index"] == index and r["checkpoint"] == row["checkpoint"] and r["x"] == row["x"] and tree_rect.top+30 < r["y"] < tree_rect.bottom-20), None)
                        if refreshed is None:
                            continue
                        row = refreshed
                        if not row_matches(row):
                            raise RuntimeError("Refreshed finding could not be verified")
                    evidence_attempted.add(index)
                    print("Evidence attempt:", index, row["checkpoint"], flush=True)
                    try:
                        if ctypes.windll.user32.GetForegroundWindow() != native.handle:
                            native.set_focus()
                        mouse.click(coords=(min(row["x"]+10, tree_rect.right-30), row["y"]))
                        evidence = reader.capture(row["checkpoint"])
                        if not row_matches(row, selected=True):
                            raise RuntimeError("Selected finding could not be verified")
                        if evidence:
                            size = len(evidence.get("evidenceImage", ""))
                            if evidence_bytes + size > max_evidence_bytes:
                                print("Evidence size budget reached:", index, flush=True)
                                evidence.pop("evidenceImage", None)
                                evidence["evidenceAvailable"] = False
                                size = 0
                            evidence_bytes += size
                            targets[index]["visualEvidence"] = evidence
                            if evidence.get("evidenceAvailable"):
                                evidence_by_index[index] = evidence
                                print("Evidence captured:", index, row["checkpoint"], flush=True)
                    except Exception as exc:
                        evidence_error = str(exc)
                        print("Evidence unavailable:", index, repr(exc), flush=True)
                    # Reuse only when selection and viewport anchors are confirmed.
                    if (row_matches(row, selected=True)
                            and row_matches(rows[0]) and row_matches(rows[-1])):
                        reused_viewports += 1
                    else:
                        rows = read_rows(light=True)
                    stalled = 0
                    continue
                before = signature(rows)
                previous_safe = [r["index"] for r in rows if tree_rect.top+30 < r["y"] < tree_rect.bottom-20]
                for _ in range(evidence_step):
                    mouse.scroll(coords=scroll_point, wheel_dist=-1)
                    time.sleep(0.04)
                scroll_batches += 1
                time.sleep(0.25)
                rows = read_rows(light=True)
                if not rows:
                    raise RuntimeError("Evidence viewport disappeared")
                # Preserve overlap of clickable rows, not merely visible rows.
                while previous_safe:
                    current_safe = [r["index"] for r in rows if tree_rect.top+30 < r["y"] < tree_rect.bottom-20]
                    if current_safe and min(current_safe) <= max(previous_safe)+1:
                        break
                    prior = signature(rows)
                    mouse.scroll(coords=scroll_point, wheel_dist=1)
                    time.sleep(0.2)
                    rows = read_rows(light=True)
                    if not rows or signature(rows) == prior:
                        raise RuntimeError("Could not recover evidence viewport overlap")
                    evidence_step = max(1, evidence_step-1)
                if signature(rows) == before:
                    stalled += 1
                    if stalled >= 3:
                        print("Evidence scroll stopped at indices:", [r["index"] for r in rows], flush=True)
                        break
                else:
                    stalled = 0
        except Exception as exc:
            evidence_error = str(exc)
            print("Evidence traversal stopped:", repr(exc), flush=True)
    print("Evidence viewport read metrics:", read_metrics, flush=True)
    print("Evidence viewport reuses:", reused_viewports, flush=True)
    if targets:
        print("Evidence scroll batches:", locals().get("scroll_batches", 0), flush=True)
    print("Evidence unattempted indices:", sorted(set(targets)-evidence_attempted), flush=True)
    print("Evidence phase seconds:", round(time.monotonic() - evidence_started, 2), flush=True)
    print("Total detail seconds:", round(time.monotonic() - started, 2), flush=True)
    print("Evidence attempted:", len(evidence_attempted), "/", len(targets), flush=True)

    print(
        "Evidence extraction completed:",
        len(evidence_by_index),
        "/",
        len(targets),
        flush=True
    )



    result = {
        "totalRows": len(ordered),
        "treeComplete": True,
        "evidenceCandidateCount": len(targets),
        "evidenceAttemptedCount": len(evidence_attempted),
        "evidenceUnattemptedIndices": sorted(set(targets)-evidence_attempted),
        "evidenceTraversalComplete": set(targets) == evidence_attempted and evidence_error is None,
        "expandedNodes": expanded,
        "evidenceCount": len(evidence_by_index),
        "tree": roots,
        "rawRows": ordered
    }

    return result
