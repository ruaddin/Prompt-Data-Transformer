# CSV Column Tool — Specification

A browser-based CSV processing tool hosted on GitHub Pages, built with PyScript (no server required).

---

## Overview

Users drop a CSV file into the tool, manipulate its columns and data in-browser, then export a processed CSV. All processing runs client-side via PyScript (Pyodide). No data leaves the browser.

---

## Tech Stack

| Layer | Choice |
|---|---|
| Hosting | GitHub Pages (static) |
| Runtime | PyScript (Pyodide WASM) |
| Python libs | `pandas`, `re`, `json`, `io` (all available in Pyodide) |
| UI | Vanilla HTML/CSS + PyScript DOM bindings |
| Drag-and-drop | Browser File API |

---

## Features

### 1. CSV Drop Zone

- A prominent drop zone accepts a `.csv` file via drag-and-drop or click-to-browse.
- On load, the file is parsed with `pandas.read_csv`.
- If row 0 is not the header (e.g. Lionbridge-style exports), a **"Skip first row"** checkbox lets the user re-parse with `header=1`.
- A preview table shows the first 5 rows after parse.

---

### 2. Column List Display

After parse, all column names are listed in a panel. Each column shows:

- Column name
- Inferred dtype (e.g. `string`, `int`, `float`)
- Non-null count

---

### 3. Column Selection

- Checkboxes next to each column name let the user choose which columns to include in the export.
- **Select All / Deselect All** buttons.
- Newly created columns (from features 5 and 6 below) appear at the bottom of the list and are selected by default.

---

### 4. Column Reordering

- Selected columns appear in a separate **Export Order** panel as a draggable list.
- The user drags rows to set the column order in the exported CSV.
- A live mini-preview (first 3 rows) updates as the order changes.

---

### 5. Pretty Print

Applies the logic from `prettyprint_prompt_history.ipynb`:

- The user picks any column from a dropdown.
- Clicking **Pretty Print Column** runs:

```python
def pretty_print_value(value):
    if pd.isna(value) or str(value).strip() == '':
        return value
    return str(value).strip().replace('\\n', '\n')
```

- The transformation is applied **in-place** on the selected column (or optionally written to a new column named `<col>_prettyprint`).
- The preview table updates to show the result.

---

### 6. Regex Extractor → New Column

- User inputs:
  - **Source column** (dropdown)
  - **Regex pattern** (text input, validated in real-time)
  - **Capture group index** (number input, default `1`)
  - **New column name** (text input)
- Clicking **Extract** runs:

```python
df[new_col] = df[source_col].apply(
    lambda x: m.group(group_idx)
    if (m := re.search(pattern, str(x))) else ''
)
```

- A live match preview shows the first 3 matched values before committing.
- Multiple regex extractions can be chained; each creates a new column appended to the list.

---

### 7. Response Combiner

Applies the logic from `response_converter.py`:

#### 7a. Split Prompt / Prompt History

- Source column: user selects a column (typically `prompt`).
- Clicking **Split Prompt** runs:

```python
def split_prompt(text):
    match = re.search(r'"([^"]+)"\]$', str(text))
    if match:
        prompt = match.group(1)
        prompt_history = text[:match.start()].rstrip(", ").lstrip("[")
        return prompt, prompt_history
    return text, ""
```

- Writes two new columns: `prompt` (extracted) and `promptHistory` (remainder).

#### 7b. Build Responses JSON

- User selects up to 4 response columns (e.g. `response1`, `response2`, …).
- User can optionally set custom model name labels for each (defaults to the column name).
- Clicking **Combine Responses** runs:

```python
def build_response_json(row, cols, labels):
    result = [
        {"modelName": label, "response": row[col]}
        for col, label in zip(cols, labels)
    ]
    return json.dumps(result, ensure_ascii=False)

df['responses'] = df.apply(lambda r: build_response_json(r, cols, labels), axis=1)
```

- Writes the result to a new `responses` column.

---

### 8. Export as CSV

- **Export CSV** button downloads the processed dataframe.
- Export respects:
  - Column selection (feature 3)
  - Column order (feature 4)
  - All in-place transformations (pretty print, regex, response combiner)
- Output filename defaults to `<original_stem>_processed.csv`.
- Uses `df.to_csv(index=False)` written to a Blob URL in-browser.

---

## UI Layout

```
┌──────────────────────────────────────────────────────────┐
│  CSV Column Tool                              [GitHub ↗]  │
├──────────────────────────────────────────────────────────┤
│  ┌──────────────────────────────────────────────────┐    │
│  │          Drop CSV here or click to browse        │    │
│  └──────────────────────────────────────────────────┘    │
│  [ ] Skip first row (header on row 1)                    │
├─────────────────────┬────────────────────────────────────┤
│  COLUMNS            │  EXPORT ORDER                      │
│  ☑ col_a            │  ≡ col_a                           │
│  ☑ col_b            │  ≡ col_c                           │
│  ☐ col_c  ← drag → │  ≡ responses  (new)                │
│  ☑ responses (new)  │                                    │
│  [Select All]       │                                    │
│  [Deselect All]     │                                    │
├─────────────────────┴────────────────────────────────────┤
│  TRANSFORMATIONS                                         │
│                                                          │
│  Pretty Print   Column: [________▼]  [Apply]            │
│                                                          │
│  Regex Extract  Source: [________▼]  Pattern: [______]  │
│                 Group:  [1]  New col: [________]  [Add]  │
│                                                          │
│  Response Combiner                                       │
│    Split Prompt  Source col: [________▼]  [Split]       │
│    Combine Responses                                     │
│      Col 1: [________▼]  Label: [response1]             │
│      Col 2: [________▼]  Label: [response2]             │
│      Col 3: [________▼]  Label: [response3]             │
│      Col 4: [________▼]  Label: [response4]             │
│      [Combine → responses col]                          │
├──────────────────────────────────────────────────────────┤
│  PREVIEW  (first 5 rows)                                 │
│  ┌────────┬─────────┬───────────────────────────────┐   │
│  │ col_a  │  col_b  │  responses                    │   │
│  │ …      │  …      │  […]                          │   │
│  └────────┴─────────┴───────────────────────────────┘   │
├──────────────────────────────────────────────────────────┤
│                          [Export CSV ↓]                  │
└──────────────────────────────────────────────────────────┘
```

---

## File Structure (GitHub Pages repo)

```
/
├── index.html          # Single-page app; PyScript loaded via CDN
├── main.py             # All Python logic (imported by PyScript)
├── style.css           # Styles
└── README.md
```

`main.py` is loaded by PyScript as a module — no build step needed.

---

## Error Handling

| Scenario | Behavior |
|---|---|
| Non-CSV file dropped | Show inline error, reject file |
| Regex syntax error | Show red border + error message in real time |
| Regex group index out of range | Warn user, fill column with empty string |
| Column not found for split/combine | Show descriptive error alert |
| Export with no columns selected | Disable Export button |

---

## Out of Scope (v1)

- Multi-file merge
- Row filtering
- Column rename
- Undo/redo history
- Server-side processing
