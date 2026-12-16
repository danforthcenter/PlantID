"""Build one ID column from several data columns, e.g. MN106_HN_p1_r1.

Each part names a column and optional text written before and after its value,
so a PlantNumber of 1 with prefix "p" becomes "p1". Parts are joined in order
with a delimiter.
"""
import pandas as pd

DEFAULT_COMBINED_COLUMN = "Combined_ID"


def clean_parts(parts):
    """Parts as a list of {"column", "prefix", "suffix"} dicts, dropping
    anything malformed (for example from a hand-edited layout file)."""
    cleaned = []
    for part in parts if isinstance(parts, list) else []:
        if isinstance(part, str):
            part = {"column": part}
        if not isinstance(part, dict) or not isinstance(part.get("column"), str):
            continue
        cleaned.append({
            "column": part["column"],
            "prefix": str(part.get("prefix") or ""),
            "suffix": str(part.get("suffix") or ""),
        })
    return cleaned


def combined_values(df, parts, delimiter):
    """Return a Series with the combined ID for every row."""
    pieces = []
    for part in parts:
        values = df[part["column"]].apply(lambda value: "" if pd.isna(value) else str(value))
        pieces.append(part["prefix"] + values + part["suffix"])
    if not pieces:
        return pd.Series([""] * len(df), index=df.index, dtype=object)
    combined = pieces[0]
    for piece in pieces[1:]:
        combined = combined + delimiter + piece
    return combined


def build_combined_dataframe(df, enabled, column_name, parts, delimiter):
    """Return (dataframe, new column or None, error or None).

    The new column is placed first so it reads as the row's ID. Nothing is
    added when the feature is off, no fields are chosen, or the name clashes
    with an existing column.
    """
    if df is None or not enabled:
        return df, None, None
    column_name = (column_name or "").strip()
    if not column_name:
        return df, None, "Enter a name for the new ID column."
    parts = [part for part in clean_parts(parts) if part["column"] in df.columns]
    if not parts:
        return df, None, "Choose at least one field to combine."
    if column_name in df.columns:
        return df, None, f'The data already has a column named "{column_name}". Choose another name.'

    result = df.copy()
    result.insert(0, column_name, combined_values(df, parts, delimiter or ""))
    return result, column_name, None


def rows_with_blank_parts(df, parts):
    """How many rows have a blank value in at least one combined field."""
    parts = [part for part in clean_parts(parts) if part["column"] in df.columns]
    if not parts or df.empty:
        return 0
    blank = pd.Series(False, index=df.index)
    for part in parts:
        blank |= df[part["column"]].apply(lambda value: pd.isna(value) or str(value).strip() == "")
    return int(blank.sum())
