"""
main.py — CSV Column Tool (PyScript/Pyodide)

All Python logic for the browser-based CSV processor.
Called from index.html via PyScript event bindings.
"""

import re
import json
import io
import csv as _csv
import pandas as pd
from js import document, URL, Blob, console, Object
from pyodide.ffi import create_proxy, to_js


# ---------------------------------------------------------------------------
# Module state
# ---------------------------------------------------------------------------

_df: pd.DataFrame | None = None          # working dataframe
_filename: str = "file"                  # original filename stem
_export_order: list[str] = []            # column order for export
_new_columns: set[str] = set()           # columns added by transformations


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _set_status(message: str, error: bool = False) -> None:
    el = document.getElementById("status")
    if el:
        el.textContent = message
        el.className = "status-error" if error else "status-ok"


def _require_df() -> bool:
    if _df is None:
        _set_status("No CSV loaded yet.", error=True)
        return False
    return True


def _refresh_all_ui() -> None:
    """Re-render every UI section that depends on the current dataframe."""
    _render_column_list()
    _render_export_order()
    _render_preview()
    _populate_dropdowns()


def _col_info(col: str) -> str:
    """Return a short dtype label for a column."""
    dtype = _df[col].dtype
    if pd.api.types.is_integer_dtype(dtype):
        return "int"
    if pd.api.types.is_float_dtype(dtype):
        return "float"
    if pd.api.types.is_bool_dtype(dtype):
        return "bool"
    return "string"


# ---------------------------------------------------------------------------
# 1. CSV loading
# ---------------------------------------------------------------------------

def load_csv(content: str, filename: str, skip_first_row: bool = False) -> None:
    """
    Parse CSV text content into the working dataframe.
    Called from JS after FileReader finishes.
    """
    global _df, _filename, _export_order, _new_columns

    try:
        header_row = 1 if skip_first_row else 0
        _df = pd.read_csv(io.StringIO(content), header=header_row)
        _filename = filename.rsplit(".", 1)[0]   # stem only
        _export_order = list(_df.columns)
        _new_columns = set()
        _set_status(f"Loaded '{filename}' — {len(_df)} rows, {len(_df.columns)} columns.")
        _refresh_all_ui()
    except Exception as e:
        _set_status(f"Failed to parse CSV: {e}", error=True)


# ---------------------------------------------------------------------------
# 2 & 3. Column list rendering + selection
# ---------------------------------------------------------------------------

def _render_column_list() -> None:
    container = document.getElementById("column-list")
    if not container or _df is None:
        return

    container.innerHTML = ""
    for col in _df.columns:
        non_null = int(_df[col].notna().sum())
        dtype_label = _col_info(col)
        is_new = col in _new_columns

        row = document.createElement("div")
        row.className = "col-row"

        cb = document.createElement("input")
        cb.type = "checkbox"
        cb.checked = col in _export_order
        cb.dataset.col = col
        cb.addEventListener("change", create_proxy(_on_column_checkbox_change))

        label = document.createElement("label")
        label.textContent = col
        if is_new:
            label.textContent += " ✦"
            label.title = "New column"

        meta = document.createElement("span")
        meta.className = "col-meta"
        meta.textContent = f"{dtype_label} · {non_null} non-null"

        row.appendChild(cb)
        row.appendChild(label)
        row.appendChild(meta)
        container.appendChild(row)


def _on_column_checkbox_change(event) -> None:
    col = event.target.dataset.col
    checked = event.target.checked
    if checked and col not in _export_order:
        _export_order.append(col)
    elif not checked and col in _export_order:
        _export_order.remove(col)
    _render_export_order()
    _render_preview()


def select_all_columns(_event=None) -> None:
    if not _require_df():
        return
    global _export_order
    _export_order = list(_df.columns)
    _render_column_list()
    _render_export_order()
    _render_preview()


def deselect_all_columns(_event=None) -> None:
    if not _require_df():
        return
    global _export_order
    _export_order = []
    _render_column_list()
    _render_export_order()
    _render_preview()


# ---------------------------------------------------------------------------
# 4. Export order panel (drag-and-drop handled in JS; Python syncs state)
# ---------------------------------------------------------------------------

def _render_export_order() -> None:
    container = document.getElementById("export-order-list")
    if not container:
        return

    container.innerHTML = ""
    for col in _export_order:
        item = document.createElement("div")
        item.className = "order-item"
        item.draggable = True
        item.dataset.col = col
        item.textContent = f"≡  {col}"
        if col in _new_columns:
            item.textContent += " ✦"
        container.appendChild(item)

    # Wire drag events from JS side (see index.html initDragDrop())
    document.dispatchEvent(
        _make_custom_event("reorder-rendered")
    )


def _make_custom_event(name: str):
    from js import CustomEvent
    return CustomEvent.new(name)


def sync_export_order(ordered_cols_js) -> None:
    """
    Called from JS drag-drop handler after user reorders the list.
    ordered_cols_js is a JS array of column name strings.
    """
    global _export_order
    _export_order = list(ordered_cols_js)
    _render_preview()


# ---------------------------------------------------------------------------
# 5. Pretty print
# ---------------------------------------------------------------------------

def _pretty_print_value(value):
    if pd.isna(value) or str(value).strip() == "":
        return value
    return str(value).strip().replace("\\n", "\n")


def apply_pretty_print(_event=None) -> None:
    if not _require_df():
        return

    col = document.getElementById("pp-col-select").value
    inplace = document.getElementById("pp-inplace").checked

    if col not in _df.columns:
        _set_status(f"Column '{col}' not found.", error=True)
        return

    if inplace:
        _df[col] = _df[col].apply(_pretty_print_value)
        _set_status(f"Pretty-printed '{col}' in place.")
    else:
        new_col = f"{col}_prettyprint"
        _df[new_col] = _df[col].apply(_pretty_print_value)
        _new_columns.add(new_col)
        _export_order.append(new_col)
        _set_status(f"Created new column '{new_col}'.")

    _refresh_all_ui()


# ---------------------------------------------------------------------------
# 6. Regex extractor → new column
# ---------------------------------------------------------------------------

def _safe_extract(pattern: str, text: str, group_idx: int) -> str:
    try:
        m = re.search(pattern, str(text))
        if m:
            return m.group(group_idx)
        return ""
    except (IndexError, re.error):
        return ""


def preview_regex(_event=None) -> None:
    """Show live match preview for first 3 rows — no df mutation."""
    container = document.getElementById("regex-preview")
    if not container:
        return
    if _df is None:
        container.textContent = ""
        return

    pattern = document.getElementById("regex-pattern").value
    col = document.getElementById("regex-source-col").value
    group_str = document.getElementById("regex-group").value

    try:
        group_idx = int(group_str) if group_str else 1
        re.compile(pattern)   # validate
    except re.error as e:
        container.textContent = f"Regex error: {e}"
        container.className = "preview-error"
        return
    except ValueError:
        container.textContent = "Group index must be an integer."
        container.className = "preview-error"
        return

    if col not in (_df.columns if _df is not None else []):
        container.textContent = ""
        return

    results = []
    for val in _df[col].head(3):
        extracted = _safe_extract(pattern, val, group_idx)
        results.append(f"{str(val)[:60]!r}  →  {extracted!r}")

    container.textContent = "\n".join(results) if results else "(no rows)"
    container.className = "preview-ok"


def apply_regex_extract(_event=None) -> None:
    if not _require_df():
        return

    pattern = document.getElementById("regex-pattern").value
    col = document.getElementById("regex-source-col").value
    group_str = document.getElementById("regex-group").value
    new_col = document.getElementById("regex-new-col").value.strip()

    if not pattern:
        _set_status("Enter a regex pattern.", error=True)
        return
    if not new_col:
        _set_status("Enter a name for the new column.", error=True)
        return
    if col not in _df.columns:
        _set_status(f"Source column '{col}' not found.", error=True)
        return

    try:
        re.compile(pattern)
        group_idx = int(group_str) if group_str else 1
    except re.error as e:
        _set_status(f"Regex error: {e}", error=True)
        return
    except ValueError:
        _set_status("Group index must be an integer.", error=True)
        return

    _df[new_col] = _df[col].apply(
        lambda x: _safe_extract(pattern, x, group_idx)
    )
    _new_columns.add(new_col)
    _export_order.append(new_col)
    _set_status(f"Created column '{new_col}' from '{col}' using regex.")
    _refresh_all_ui()


# ---------------------------------------------------------------------------
# 7a. Split prompt / prompt history
# ---------------------------------------------------------------------------

def _split_prompt(text: str) -> tuple[str, str]:
    match = re.search(r'"([^"]+)"\]$', str(text))
    if match:
        prompt = match.group(1)
        prompt_history = text[: match.start()].rstrip(", ").lstrip("[")
        return prompt, prompt_history
    return text, ""


def apply_split_prompt(_event=None) -> None:
    if not _require_df():
        return

    col = document.getElementById("split-col-select").value
    if col not in _df.columns:
        _set_status(f"Column '{col}' not found.", error=True)
        return

    results = _df[col].apply(lambda x: pd.Series(_split_prompt(x)))
    _df["prompt"] = results[0]
    _df["promptHistory"] = results[1]

    for new_col in ("prompt", "promptHistory"):
        _new_columns.add(new_col)
        if new_col not in _export_order:
            _export_order.append(new_col)

    _set_status("Split prompt into 'prompt' and 'promptHistory' columns.")
    _refresh_all_ui()


# ---------------------------------------------------------------------------
# 7b. Combine responses → JSON column
# ---------------------------------------------------------------------------

def _build_response_json(row, cols: list[str], labels: list[str]) -> str:
    result = [
        {"modelName": label, "response": row[col]}
        for col, label in zip(cols, labels)
        if col and col in _df.columns
    ]
    return json.dumps(result, ensure_ascii=False)


def apply_combine_responses(_event=None) -> None:
    if not _require_df():
        return

    cols = []
    labels = []
    for i in range(1, 5):
        col_el = document.getElementById(f"resp-col-{i}")
        label_el = document.getElementById(f"resp-label-{i}")
        if col_el and col_el.value:
            cols.append(col_el.value)
            labels.append(label_el.value if label_el.value else col_el.value)

    if not cols:
        _set_status("Select at least one response column.", error=True)
        return

    missing = [c for c in cols if c not in _df.columns]
    if missing:
        _set_status(f"Columns not found: {missing}", error=True)
        return

    _df["responses"] = _df.apply(
        lambda row: _build_response_json(row, cols, labels), axis=1
    )
    _new_columns.add("responses")
    if "responses" not in _export_order:
        _export_order.append("responses")

    _set_status(f"Combined {len(cols)} response column(s) into 'responses'.")
    _refresh_all_ui()


# ---------------------------------------------------------------------------
# Preview table
# ---------------------------------------------------------------------------

def _render_preview() -> None:
    container = document.getElementById("preview-table-wrap")
    if not container or _df is None:
        return

    cols = [c for c in _export_order if c in _df.columns]
    if not cols:
        container.innerHTML = "<p class='muted'>No columns selected.</p>"
        _update_export_button()
        return

    preview_df = _df[cols].head(5)
    table_html = preview_df.to_html(
        index=False,
        border=0,
        classes="preview-table",
        na_rep="",
        escape=True,
    )
    container.innerHTML = table_html
    _update_export_button()


def _update_export_button() -> None:
    btn = document.getElementById("export-btn")
    if btn:
        has_cols = bool(_export_order) and _df is not None
        btn.disabled = not has_cols


# ---------------------------------------------------------------------------
# Dropdown population
# ---------------------------------------------------------------------------

def _populate_dropdowns() -> None:
    if _df is None:
        return
    cols = list(_df.columns)
    ids = [
        "pp-col-select",
        "regex-source-col",
        "split-col-select",
        "resp-col-1",
        "resp-col-2",
        "resp-col-3",
        "resp-col-4",
    ]
    for el_id in ids:
        el = document.getElementById(el_id)
        if not el:
            continue
        current = el.value
        el.innerHTML = ""
        # blank option for response cols (optional)
        if el_id.startswith("resp-col"):
            blank = document.createElement("option")
            blank.value = ""
            blank.textContent = "— none —"
            el.appendChild(blank)
        for col in cols:
            opt = document.createElement("option")
            opt.value = col
            opt.textContent = col
            if col == current:
                opt.selected = True
            el.appendChild(opt)


# ---------------------------------------------------------------------------
# 8. Export CSV
# ---------------------------------------------------------------------------

def export_csv(_event=None) -> None:
    if not _require_df():
        return

    cols = [c for c in _export_order if c in _df.columns]
    if not cols:
        _set_status("No columns selected for export.", error=True)
        return

    csv_text = _df[cols].to_csv(index=False, quoting=_csv.QUOTE_ALL, lineterminator="\r\n")
    out_filename = f"{_filename}_processed.csv"

    # Create a Blob URL and trigger download via a temporary <a> element
    blob = Blob.new([csv_text], to_js({"type": "text/csv"}))
    url = URL.createObjectURL(blob)

    a = document.createElement("a")
    a.href = url
    a.download = out_filename
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)

    _set_status(f"Exported '{out_filename}' ({len(cols)} columns, {len(_df)} rows).")


# ---------------------------------------------------------------------------
# Expose public API to JS
# ---------------------------------------------------------------------------

# These proxies let index.html call Python functions directly.
load_csv_proxy            = create_proxy(load_csv)
select_all_proxy          = create_proxy(select_all_columns)
deselect_all_proxy        = create_proxy(deselect_all_columns)
apply_pretty_print_proxy  = create_proxy(apply_pretty_print)
preview_regex_proxy       = create_proxy(preview_regex)
apply_regex_proxy         = create_proxy(apply_regex_extract)
apply_split_proxy         = create_proxy(apply_split_prompt)
apply_combine_proxy       = create_proxy(apply_combine_responses)
sync_order_proxy          = create_proxy(sync_export_order)
export_csv_proxy          = create_proxy(export_csv)
